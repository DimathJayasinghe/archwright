# repair-desk

Tenants of property management companies report repairs here. Each company sees its own work
orders, assigns contractors, and gets photos from tenants. Three companies use it today, about
2,000 units. We are onboarding two larger companies (about 30,000 units) next quarter.

Run: `docker build -t repair-desk . && docker run -p 80:8000 repair-desk`

Architecture: see `docs/architecture-map.md`. A pre-commit hook marks its outdated rows. Install it
once per clone: `cp tools/pre-commit .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit`
