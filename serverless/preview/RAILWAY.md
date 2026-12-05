# Railway isolated UI preview

Select the feature/railway-preview branch and set the service root directory to /serverless/preview. Railway detects the Dockerfile. Configure the healthcheck path as /health and use the injected PORT variable. Generate an HTTPS domain for the preview service. No tokens, volume or database are needed for this phase.

This service exposes only the read-only dashboard design and a health endpoint. No live bot, APK uploads/imports, release publication, or analytics are enabled. Do not point production credentials at it.

The existing backend needs a separate authenticated API design, persistent storage, Android SDK verification, owner-reviewed independent templates, publisher authorization and abuse controls before production. Do not expose its internal routes publicly. Resource consumption and costs are not measured yet.

References:
https://docs.railway.com/builds/dockerfiles
https://docs.railway.com/deployments/healthchecks
