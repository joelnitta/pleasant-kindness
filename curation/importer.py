"""Update the unchecked names and genera from GitHub, and the curators."""
import csv
import io
from datetime import date

import requests
from django.db import transaction

from .models import (
    CuratedTaxon, Curator, DataUpdate, Genus, UncheckedName,
)
from .rhakhis import RhakhisError, fetch_curators

NAMES_URL = (
    'https://raw.githubusercontent.com/pteridogroup/ppg/main/data/ppg.csv'
)
NAME_COLUMNS = {
    'taxonID', 'scientificName', 'scientificNameAuthorship', 'taxonRank',
    'parentNameUsageID', 'namePublishedIn', 'taxonomicStatus',
    'acceptedNameUsageID', 'created', 'modified',
}
# PPG has about 76,000 names. Far fewer means that something went wrong.
MIN_NAMES = 50_000
# Likewise, PPG has about 85 curators.
MIN_CURATORS = 30
# The PPG data starts at class, but some people are assigned a phylum. WFO IDs of
# each phylum and its only class: Lycopodiophyta and Polypodiophyta.
CLASS_OF_PHYLUM = {
    'wfo-4100003337': 'wfo-4100003338',
    'wfo-4100004643': 'wfo-4100003341',
}


class UpdateError(Exception):
    """A problem to show to the person running the update."""


def clean(value):
    value = ' '.join((value or '').split())
    return '' if value == 'NA' else value


def read_csv(url, columns):
    try:
        response = requests.get(url, timeout=(10, 60))
        response.raise_for_status()
    except requests.RequestException as error:
        raise UpdateError(f'Could not download {url}: {error}') from error
    reader = csv.DictReader(io.StringIO(response.content.decode('utf-8-sig')))
    missing = columns - set(reader.fieldnames or [])
    if missing:
        raise UpdateError(
            f'{url} has no column {", ".join(sorted(missing))}.'
        )
    return [{key: clean(row[key]) for key in row if key} for row in reader]


def lineage(taxon, taxa):
    """A taxon and each taxon above it."""
    found = {}
    while taxon and taxon['taxonID'] not in found:
        found[taxon['taxonID']] = taxon
        taxon = taxa.get(taxon['parentNameUsageID'])
    return list(found.values())


def find_above(taxon, rank, taxa):
    """The taxon of this rank that a taxon is in, or is itself."""
    return next(
        (t for t in lineage(taxon, taxa) if t['taxonRank'] == rank), None
    )


def genus_lookup(names, taxa):
    """Accepted genus for each genus name, including unambiguous synonyms."""
    accepted = {
        taxon['scientificName']: taxon['scientificName']
        for taxon in taxa.values() if taxon['taxonRank'] == 'genus'
    }
    synonyms = {}
    for row in names:
        if row['taxonRank'] == 'genus' and row['taxonomicStatus'] == 'synonym':
            genus = find_above(
                taxa.get(row['acceptedNameUsageID']), 'genus', taxa
            )
            synonyms.setdefault(row['scientificName'], set()).add(
                genus and genus['scientificName']
            )
    return {
        name: genera.pop() for name, genera in synonyms.items()
        if len(genera) == 1
    } | accepted


def update_names():
    """Replace names and genera. If anything fails, the old data stays."""
    names = read_csv(NAMES_URL, NAME_COLUMNS)
    if len(names) < MIN_NAMES:
        raise UpdateError(f'Only {len(names)} names were found.')

    taxa = {
        row['taxonID']: row for row in names
        if row['taxonomicStatus'] == 'accepted'
    }
    genus_of = genus_lookup(names, taxa)
    unchecked = [r for r in names if r['taxonomicStatus'] == 'unchecked']

    with transaction.atomic():
        UncheckedName.objects.all().delete()
        Genus.objects.all().delete()

        genera = {
            genus.name: genus for genus in Genus.objects.bulk_create(
                Genus(
                    name=taxon['scientificName'],
                    family=(find_above(taxon, 'family', taxa) or {}).get(
                        'scientificName', ''),
                    lineage=[
                        [t['taxonID'], t['taxonRank'], t['scientificName']]
                        for t in lineage(taxon, taxa)
                    ],
                )
                for taxon in taxa.values() if taxon['taxonRank'] == 'genus'
            )
        }
        UncheckedName.objects.bulk_create(
            (
                UncheckedName(
                    wfo_id=row['taxonID'],
                    name=row['scientificName'],
                    authors=row['scientificNameAuthorship'],
                    published_in=row['namePublishedIn'],
                    created=date.fromisoformat(row['created']),
                    genus_name=genus_name,
                    genus=genera.get(genus_of.get(genus_name)),
                )
                for row in unchecked
                for genus_name in [row['scientificName'].split()[0]]
            ),
            batch_size=500,
        )
        return DataUpdate.objects.create(
            data_date=max(row['modified'] for row in names),
            unchecked=len(unchecked),
        )


def update_curators():
    """Replace the curators with those in Rhakhis. Returns their number."""
    # Rhakhis covers all plants. Keep only people who can edit PPG genera.
    ppg = {
        wfo_id: rank for genus in Genus.objects.all()
        for wfo_id, rank, _ in genus.lineage
    }
    if not ppg:
        raise UpdateError('There are no genera yet. Run "update_names" first.')
    try:
        editors = fetch_curators()
    except RhakhisError as error:
        raise UpdateError(error) from error
    curators = {}
    for name, orcid, taxa in editors:
        taxa = {CLASS_OF_PHYLUM.get(wfo_id, wfo_id) for wfo_id in taxa}
        if orcid and taxa & set(ppg):
            curators[orcid] = (name, taxa & set(ppg))
    if len(curators) < MIN_CURATORS:
        raise UpdateError(f'Only {len(curators)} curators were found.')

    with transaction.atomic():
        Curator.objects.all().delete()
        for orcid, (name, taxa) in curators.items():
            curator = Curator.objects.create(
                name=name or orcid, orcid=orcid,
                is_administrator=any(ppg[t] == 'class' for t in taxa),
            )
            CuratedTaxon.objects.bulk_create(
                CuratedTaxon(curator=curator, wfo_id=wfo_id) for wfo_id in taxa
            )
    return len(curators)
