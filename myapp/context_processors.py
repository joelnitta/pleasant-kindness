SECTIONS = {
    'ballots': 'voting',
    'curators': 'curation',
    'leaderboard': 'curation',
    'my-genera': 'curation',
    'unchecked': 'curation',
    'staff': 'staff',
    '': 'home',
}


def section(request):
    """The menu item to highlight, from the first part of the address."""
    return {'section': SECTIONS.get(request.path.split('/')[1])}
