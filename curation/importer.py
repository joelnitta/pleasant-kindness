"""Update the unchecked names, genera and curators from public data."""
import csv
import io
import logging
from datetime import date

import requests
from django.db import transaction

from .models import Curator, DataUpdate, Genus, UncheckedName

logger = logging.getLogger(__name__)

NAMES_URL = (
    'https://raw.githubusercontent.com/pteridogroup/ppg/main/data/ppg.csv'
)
# The list of curators, until they are read from Rhakhis.
SHEET_URL = (
    'https://docs.google.com/spreadsheets/d/'
    '1E4ROaW30dj4Hig3KH8qy4p1QUuXAAUUGrZ3voGUu3hM/gviz/tq'
    '?tqx=out:csv&headers=1&sheet='
)
NAME_COLUMNS = {
    'taxonID', 'scientificName', 'scientificNameAuthorship', 'taxonRank',
    'parentNameUsageID', 'namePublishedIn', 'taxonomicStatus',
    'acceptedNameUsageID', 'created', 'modified',
}
# PPG has about 76,000 names. Far fewer means that something went wrong.
MIN_NAMES = 50_000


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


def find_above(taxon, rank, taxa):
    """The taxon of this rank that a taxon is in, or is itself."""
    seen = set()
    while taxon and taxon['taxonID'] not in seen:
        if taxon['taxonRank'] == rank:
            return taxon
        seen.add(taxon['taxonID'])
        taxon = taxa.get(taxon['parentNameUsageID'])
    return None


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


def read_curators():
    """Curators by ORCID iD, and the ORCID iDs for each genus."""
    # The sheet may contain email addresses, so take only these two columns.
    people = {
        row['name']: row['orcid'][-19:]
        for row in read_csv(SHEET_URL + 'curators', {'name', 'orcid'})
        if row['name'] and row['orcid']
    }
    by_genus = {}
    for row in read_csv(SHEET_URL + 'genera', {'genus', 'curator_1'}):
        names = {
            value for key, value in row.items()
            if key.startswith('curator_') and value
        }
        for name in names - set(people):
            logger.warning('Curator of %s has no ORCID iD', row['genus'])
        by_genus[row['genus']] = {people[n] for n in names if n in people}
    if not any(by_genus.values()):
        raise UpdateError('The curator sheet has no curators.')
    return {orcid: name for name, orcid in people.items()}, by_genus


def update():
    """Replace all data. If anything fails, the old data stays."""
    names = read_csv(NAMES_URL, NAME_COLUMNS)
    if len(names) < MIN_NAMES:
        raise UpdateError(f'Only {len(names)} names were found.')
    people, curators_by_genus = read_curators()

    taxa = {
        row['taxonID']: row for row in names
        if row['taxonomicStatus'] == 'accepted'
    }
    genus_of = genus_lookup(names, taxa)
    unchecked = [r for r in names if r['taxonomicStatus'] == 'unchecked']

    with transaction.atomic():
        UncheckedName.objects.all().delete()
        Genus.objects.all().delete()
        Curator.objects.all().delete()

        curators = {
            curator.orcid: curator for curator in Curator.objects.bulk_create(
                Curator(name=name, orcid=orcid)
                for orcid, name in people.items()
            )
        }
        genera = {
            genus.name: genus for genus in Genus.objects.bulk_create(
                Genus(
                    name=taxon['scientificName'],
                    family=(find_above(taxon, 'family', taxa) or {}).get(
                        'scientificName', ''),
                )
                for taxon in taxa.values() if taxon['taxonRank'] == 'genus'
            )
        }
        Genus.curators.through.objects.bulk_create(
            Genus.curators.through(
                genus_id=genera[name].pk, curator_id=curators[orcid].pk
            )
            for name, orcids in curators_by_genus.items() if name in genera
            for orcid in orcids
        )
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
