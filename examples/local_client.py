"""Example native API client; requires an already running local Gobshite API."""
import json
import os
from urllib.request import Request, urlopen

payload = {'source': 'The plan is complicated and will not solve the problem.',
           'style': {'dialect': 'brighton-town-boy', 'vulgarity': 80}, 'candidates': 2}
request = Request('http://127.0.0.1:8765/v1/rewrite',
                  data=json.dumps(payload).encode('utf-8'),
                  headers={'Authorization': 'Bearer ' + os.environ['GOBSHITE_API_TOKEN'],
                           'Content-Type': 'application/json'})
with urlopen(request, timeout=600) as response:
    result = json.load(response)
for candidate in result['candidates']:
    print('Structural checks:', 'pass' if candidate['validation']['passed'] else 'failed')
    print(candidate['output'])
    print('Human review required.\n')
