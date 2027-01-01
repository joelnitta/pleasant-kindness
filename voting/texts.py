"""Text for staff to copy into emails and GitHub, as ppg-voting produced."""


def announcement(ballot, url):
    proposals = '\n'.join(
        f'- {p.issue_number}. {p.title}\n  {p.url}'
        for p in ballot.proposals.all()
    )
    return f'''Subject: {ballot} (Voting Period {ballot.voting_period})

Dear PPG members,

{ballot} is ready. The proposals are:

{proposals}

Please log in to the PPG Members Portal to vote:
{url}

Discussion and voting take place at the same time. Please read the discussion of each proposal on GitHub, and add your comments there.

If you do not have an account yet, sign up with the email address that is registered with PPG.

You can change your vote at any time until the deadline, {ballot.deadline}.

Thank you very much for your participation in PPG!
'''


def result_email(ballot):
    results = '\n\n'.join(
        f"- {p.issue_number}. {p.title}\n  {p.yes} 'Yes' votes "
        f"({p.yes_percent}%) and {p.no} 'No' votes ({p.no_percent}%). "
        f'The proposal {p.result}.\n  {p.url}'
        for p in ballot.proposals.all()
    )
    return f'''Subject: {ballot} Results

{ballot} Results (Voting Period {ballot.voting_period})

{results}

Please note the following:
- Numbering of proposals is unique, but not consecutive (some numbers may be skipped).
- At least 2/3 of the 'Yes' and 'No' votes is required to pass. Abstentions are not counted.

Thank you very much for your participation in PPG!
'''


def github_comment(proposal):
    ballot = proposal.ballot
    return (
        f'This proposal was voted on during {ballot} (voting period '
        f'{ballot.voting_period}). A total of {proposal.total} votes were '
        f"cast. There were {proposal.yes} 'Yes' votes "
        f"({proposal.yes_percent}%) and {proposal.no} 'No' votes "
        f'({proposal.no_percent}%). The proposal {proposal.result}.'
    )
