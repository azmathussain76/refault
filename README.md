# refault
Turn every robot failure into a regression test that runs on every pull request. Built on MCAP, works with Foxglove.

## Status

Early development. This repository currently holds the v1 interface only. There is no runner or command line tool yet.

- `src/refault/contract.py`: the test case, job and result documents, and the plugin interfaces.
- `schemas/`: JSON Schemas generated from those models, for use from any language.
- `src/refault/foxglove_links.py`: builds Foxglove links that open a recording at an exact time. The format follows Foxglove's documentation and has not yet been tested against a live account.

## Development

Requires Python 3.10 or newer.

```bash
pip install -e ".[test]"
pytest
```

After changing the models, run `python scripts/generate_schemas.py` and commit the updated schemas.
