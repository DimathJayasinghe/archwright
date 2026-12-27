# repair-desk

Tenants of property management companies report repairs here. Each company sees its own work
orders, assigns contractors, and gets photos from tenants. Three companies use it today, about
2,000 units. We are onboarding two larger companies (about 30,000 units) next quarter.

Architecture: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Once per clone, run
`git config core.hooksPath .githooks` so commits that leave it out of date are blocked.

Run: `docker build -t repair-desk . && docker run -p 80:8000 repair-desk`
