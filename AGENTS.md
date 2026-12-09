# TurfMate V2

- Read PRD.md and the module issue before editing. Trace the relevant PHP behavior and keep the reference checkout unchanged.
- Use server-rendered Django and MySQL. Keep identity in accounts, shared models and business rules in core, and role-specific views, forms and URLs in the four portal apps.
- Prefer readable function-based views, Django forms, named URLs and template inheritance. Enforce role and object access on the server.
- Work in the project virtual environment. Pin tested dependencies in requirements.txt. Keep credentials in an ignored .env and publish placeholders in .env.example.
- Agree on schema changes together and record decisions in docs/DATABASE.md. Configure accounts.User before the first migration. Coordinate one migration author per shared schema change.
- Keep each change within its issue. Reuse reviewed PHP assets and document intentional differences from the reference.
- Verify with manage.py check, makemigrations --check --dry-run, migrate and test against local MySQL. Include relevant test results and UI screenshots in review.
- Review the diff together. Get explicit approval before committing or pushing, and teammate approval before merging.
