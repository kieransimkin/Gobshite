"""Native API client; requires a running authenticated Gobshite daemon."""
from gobshite.client import DaemonClient

client = DaemonClient()
job = client.submit('rewrite', {
    'source': 'The plan is complicated and will not solve the problem.',
    'style': {'dialect': 'brighton-town-boy', 'vulgarity': 80}, 'candidates': 2,
})
state = client.wait(job['id'])
if state['status'] != 'succeeded':
    raise SystemExit(f"Job {job['id']}: {state['status']}")
result = client.result(job['id'])['value']
for candidate in result['candidates']:
    print('Structural checks:', 'pass' if candidate['validation']['passed'] else 'failed')
    print(candidate['output'])
    print('Human review required.\n')
