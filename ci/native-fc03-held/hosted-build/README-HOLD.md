# Private hosted native build fragment (HOLD / no dispatch)
Root-reviewed exact public Modbus PR6 a5c8f1f and SDK compatibility PR1
6dff018 checked out separately by immutable source/tree pins. Guard only
explicit reviewed push on refs/heads/sam/tp819-modbus-direct-fc04 in ThingsPanel/modbus-protocol-plugin on
disposable GitHub-hosted Linux X64. No PR event, no registry login, no
external device, no public package/version/relicense. Source and
corresponding source/vendor/AGPL notice closure kept in local private
runner work directory until whole synthetic lab cleanup. No binary/image/
archive/credentials or private results upload; only fixed sanitized
acceptance log from integrated owner harness.

Invoke bash build-private.sh without args with project, runner environment
and absolute TP819_BUILD_RESULT set to
RUNNER_TEMP/TP819_PROJECT/private/build-result.json. Build work under
RUNNER_TEMP/TP819_PROJECT/private/build; preserve it through genuine
isolated owner lifecycle then remove whole private lab directory.
Exact pins in pins.json; build pulls only anonymous pinned official bases,
Go modules from official public proxy/sumdb (no direct fallback), pinned
actual Alpine CA APK, then offline vendor build with network none. Image
and archive only local. Never deploy on a laptop/production socket, no
formal Modbus 1.0.7 or SDK release. Fixture semver 0.0.1 is synthetic
private provider label, artifactDigest computed from actual verified tar.
Output local JSON and sanitized image/archive/app digests, no secrets.

This is not a standalone workflow; root may compose it with owner,
publisher/Agent and simulator acceptance in the existing draft repo;
do not run remotely until exact review. Physical hardware and official
SDK licensing/version, formal provider/catalog publication remain HOLD.

Integration adjustment: build fragment guard accepts only exact reviewed PR6 branch push (not workflow_dispatch) and explicitly requires host Go 1.26.12 matching pinned native build base; no build/source-verification logic or pins changed.
