# Milestone 1 foundation audit

Audited on 2026-12-24 in a fresh copy of the project, set up by following the README, with PostgreSQL 16 in a temporary container.

## Results

| Requirement                                    | Status   | Evidence                                                                              |
| ---------------------------------------------- | -------- | ------------------------------------------------------------------------------------- |
| Clean setup from the README                    | PASS     | Python 3.12 and Node.js 24                                                            |
| Docker Compose, health check and persistence   | PASS     | Refuses a blank password. Data was identical after the container was recreated        |
| Migrations                                     | PASS     | Upgrade, downgrade and upgrade again. Models match the migration                      |
| Dataset seed                                   | PASS     | 120 restaurants, 3,000 dishes, no differing fields. A second run changed nothing      |
| Backend unit tests                             | PASS     | 24 passed                                                                             |
| Database integration tests                     | PASS     | 79 passed                                                                             |
| Frontend tests, lint, type check and build     | PASS     | 6 tests passed                                                                        |
| Ownership and referential integrity            | PASS     | Attempts to move or delete rows linked to an order were rejected                      |
| Financial precision                            | PASS     | `NUMERIC(10, 2)`. Zero, negative, NaN and infinite amounts are rejected               |
| Confirmation expiry                            | PASS     | After a fix, see below                                                                |
| Dependency reproducibility                     | PASS     | After a fix, see below. No known vulnerabilities in either lock file                  |
| Secret protection                              | PASS     | No secrets or raw data in Git history, the frontend bundle or API logs                |
| Raw dataset unchanged                          | PASS     | All six checksums match                                                               |
| Python type checking                           | DEFERRED | No type checker is configured for the backend                                         |
| Continuous integration                         | DEFERRED | Checks are run by hand                                                                |

## Fixed during the audit

- **Confirmation expiry:** the database accepted an expiry of `infinity`, and a confirmation accepted before it was requested. Both are now rejected.
- **Backend dependencies:** versions were not pinned. `backend/requirements.lock` now fixes exact versions and checksums.
- **Database health deadline:** with the CPU saturated, 100 concurrent checks took 3.05 seconds against a 3 second limit. The probe now stops after 2 seconds instead of 2.75.

## Known limitations

- Endpoints that use a database session, the seed command and Alembic can wait indefinitely if PostgreSQL freezes. Only the health check has a deadline.
- PostgreSQL silently rounds amounts with more than two decimals. The application must reject them first.
- The backend lock file was generated on Linux for Python 3.12. Other platforms may need their own.
- The PostgreSQL image follows the latest 16.x release rather than an exact version.
- Intent 6 names "Spice House 7", which is not in the dataset, so its evaluation cannot test a prompt injection. See [the dataset notes](../data/README.md#inconsistencies-in-the-intents).

## Requirements for Milestone 2

The database cannot enforce these rules on its own. The application must:

1. **Authenticate users.** Done: signup, login, evaluation tokens and the `CurrentUser` dependency. Take the user ID from the session, never from request data or the model.
2. **Limit every cart and order query to the signed-in user.** Done for carts and orders.
3. **Confirm orders in one transaction**, using the database clock for all confirmation times. Done. A confirmation now comes before its order. See [Orders](architecture.md#orders).
4. **Calculate totals on the server** from database prices, using `Decimal`. Done. The database does not check that the total equals the sum of the items.
5. **Treat order items as fixed** once created. Done. The database also enforces the order status sequence.
6. **Refuse orders** from closed restaurants, and check diet and allergens in code. Done.
7. **Set time limits** on database work in request handlers.
8. **Store a delivery address** with each order. Profiles have one, but an order needs its own copy, because the profile can change later. Done.
9. **Keep restaurant and dish text as data.** Eight descriptions contain prompt injections.
10. **Use new migrations** for schema changes once the first one has been applied to a database that matters.
