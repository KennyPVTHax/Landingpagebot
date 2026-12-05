# Landing Studio — TGCloud migration

This separate workspace preserves the existing Python application on main. Phase 1 is a local UI prototype, not a deployed service.

## Scope
- Telegram Mini App: dashboard, owner-provided two-template selection, release management, account approval and owner controls.
- TGCloud JavaScript modules and SQLite for authenticated account and review state.
- Cloudflare Pages for independent-developer pages; GitHub for project source and authorized release assets.
- Keep the existing authorization, APK signature/package validation, revocation, expiry, audit and quota boundaries. No heavyweight scanner runs in TGCloud. Public distribution must not proceed until publisher authorization, template review, managed malware screening and takedown controls are operational.
- Release imports are restricted to authorized publisher sources; untrusted URL fetching and automatic public publication are not enabled in this prototype.
- Distinguish reported aggregate release downloads from completed installations. No individual download surveillance.
- Never store API credentials in source, frontend assets or logs.

## Development milestones
1. Review the two owner template bundles and test local dashboard UI.
2. Provision a separate test bot, activate Serverless via BotFather and scaffold with `npm create @tgcloud/bot`.
3. Implement authenticated endpoints and database migrations, test approval and revocation.
4. Validate signing and managed verification outside the constrained runtime before enabling release distribution.
5. Test provider quotas, failure paths and notification limits with test data. Owner acceptance is required before deployment.

## Local preview
Open `preview/index.html` in a browser. It contains illustrative data and no live integrations.

Official platform reference: https://core.telegram.org/bots/serverless/
