# OPTUS VoiceConnect — public dashboard
Static OPTUS VoiceConnect management dashboard (UI only). The live API and all backend code remain private in the optus-voiceconnect repo. Set the API Base inside the dashboard to point at your VoiceConnect API instance.

## Verification

The dashboard is covered by a browser-driven acceptance suite that runs the real UI in
Chromium against an in-memory test double of the API contract (`tests/stub_api.py`).

```bash
pip install -r requirements-dev.txt
python3 -m pytest tests -q
```

Latency and resource measurements:

```bash
python3 tests/measure_latency.py --flow chat --samples 30 --backend-delay-ms 300
```

Current status, defects fixed, open security findings and the list of requirements that cannot
be verified without the private backend are recorded in [ACCEPTANCE_REGISTER.md](ACCEPTANCE_REGISTER.md).
