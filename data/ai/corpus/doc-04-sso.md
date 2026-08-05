# doc-04 — SSO and provisioning

SAML 2.0 single sign-on is available on Enterprise. Okta, Entra ID and Google
Workspace are supported as identity providers.

SCIM 2.0 user provisioning is supported for Okta and Entra ID only. Google
Workspace customers must manage membership through the admin API.

When SSO is enforced, password login is disabled for all members except the
break-glass owner account, which is exempt so an expired IdP certificate cannot
lock an organisation out.

Role mapping is driven by the `groups` assertion. Unmapped groups fall back to
the `member` role.
