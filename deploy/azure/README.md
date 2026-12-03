# Azure deployment (template only)

`main.bicep` describes the target shape: Container Apps for the API (internal ingress) and the UI (external),
PostgreSQL Flexible Server 16, a Log Analytics workspace and a user-assigned managed identity.

Status: **not validated here**. No Azure subscription was reachable and `az bicep build` was not run.

Before a real deployment:
1. Build and push the API and UI images; pass them as `apiImage` and `uiImage`.
2. Provide `postgresAdminPassword` as a secure deployment parameter or from Key Vault. Never commit it.
3. Replace the password login with Microsoft Entra authentication and grant the managed identity database access.
4. Keep `fixtureMode` false. The API refuses to start in `prod` when fixture mode is on.
5. Run `az bicep build --file deploy/azure/main.bicep` and a what-if deployment before applying.
