# repair-desk

Tenants of property management companies report repairs here. Each company sees its own work
orders, assigns contractors, and gets photos from tenants. Three companies use it today, about
2,000 units. We are onboarding two larger companies (about 30,000 units) next quarter.

Run: `docker build -t repair-desk . && docker run -p 80:8000 repair-desk`

Architecture: see [ARCHITECTURE.md](ARCHITECTURE.md). After changing architecture inputs,
review and refresh its source fingerprints with `python scripts/check_architecture.py --update`.
The architecture workflow checks the fingerprints on pushes and pull requests.
