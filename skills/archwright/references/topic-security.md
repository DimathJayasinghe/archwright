# Backend security

When to read this: a design exposes endpoints to untrusted users, stores personal or sensitive data, is
multi-tenant, handles money, or needs authentication, authorization, secrets management, or abuse
controls. Also use it when writing the security and abuse section.

## Contents
1. Threat model in five steps
2. Authentication
3. Authorization
4. Input, output, and injection
5. Secrets and keys
6. Data protection
7. Multi-tenancy
8. Abuse and fraud
9. Supply chain and operations
10. Security checklist for the answer

## 1. Threat model in five steps

1. List assets (data, money, availability, reputation) and actors (anonymous user, authenticated user,
   other tenant, insider, compromised service, external dependency).
2. Draw trust boundaries on the architecture diagram (internet to edge, edge to services, service to data,
   your system to third parties).
3. For each boundary crossing, walk the STRIDE categories: spoofing, tampering, repudiation, information
   disclosure, denial of service, elevation of privilege
   (https://learn.microsoft.com/en-us/azure/security/develop/threat-modeling-tool-threats).
4. Write the threat, the control, and the residual risk in a table. Include abuse cases (what a malicious
   but authorized user does), not only break-ins.
5. Rank by impact and likelihood; fix the top items in version one. Process: https://owasp.org/www-community/Threat_Modeling.

## 2. Authentication

- Do not build password storage or multi-factor flows from scratch when an identity provider or managed
  service fits. If you must store passwords: a slow memory-hard hash (Argon2id, scrypt, bcrypt) with
  per-user salts; guidance: https://cheatsheetseries.owasp.org/ and NIST 800-63B
  (https://pages.nist.gov/800-63-3/sp800-63b.html).
- Delegated sign-in: OpenID Connect on top of OAuth 2.0; use the authorization code flow with PKCE for
  public clients; follow current security best practice (RFC 9700, https://www.rfc-editor.org/rfc/rfc9700).
- Sessions or tokens: short-lived access tokens, rotating refresh tokens, revocation path, secure cookie
  flags for browser sessions, protection against CSRF where cookies are used. JWTs are signed claims, not
  a session store: validate signature, algorithm, issuer, audience, and expiry; plan revocation.
- Service-to-service: workload identity or mutual TLS, not shared static keys.
- Brute-force and credential-stuffing controls: rate limits, lockout with care, breached-password checks.

## 3. Authorization

- Decide every request in the server, close to the data, using the authenticated identity, never a client
  supplied user id. Check object-level access on every object read, update, and delete; missing
  object-level checks is the most common serious API flaw.
- Models: role-based (simple), attribute-based (context rules), relationship-based (sharing graphs;
  Zanzibar-style, https://research.google/pubs/zanzibar-googles-consistent-global-authorization-system/).
- Least privilege for users, services, and database accounts. Separate admin from runtime roles.
- Default deny. Log denials. Test authorization with negative tests per role.

## 4. Input, output, and injection

Validate on a schema at the edge (type, length, range, allowed values, size limits). Use parameterized
queries; never build queries by string formatting. Encode output for its context. Limit request body size
and nesting. For URL fetching features (previews, webhooks), block internal address ranges and
redirects to them (server-side request forgery). File uploads: verify type by content, cap size, store
outside the web root, scan if needed, never execute. Deserialize only safe formats.
Checklist source: OWASP ASVS (https://owasp.org/www-project-application-security-verification-standard/).

## 5. Secrets and keys

No secrets in source, images, or logs. Use a secrets manager with short-lived credentials, rotation,
and audit. Separate keys per environment. Encrypt with managed keys (KMS) and use envelope encryption for
bulk data. Plan for key rotation and compromise: what do you revoke, in what order?

## 6. Data protection

Classify data; collect the minimum; set retention and deletion. Encrypt in transit (TLS everywhere,
including internal hops where the threat model asks for it) and at rest. Mask personal data in logs and
analytics. Separate production data from test environments. Know the legal regimes that apply (privacy,
payment, health) and ask the user when they matter; do not guess compliance claims. Payment card data:
use a payment provider's hosted fields or tokens so card numbers never touch your servers.

## 7. Multi-tenancy

Isolation models: shared tables with a tenant column, schema per tenant, database per tenant, dedicated
stack per tenant. More isolation costs more and eases compliance. In the shared model, enforce the tenant
filter in one place (query layer or row-level security), include the tenant in cache keys and queue
messages, and test cross-tenant access. Add per-tenant rate limits and quotas to stop noisy neighbors.

## 8. Abuse and fraud

Assume every public write feature will be abused: signup spam, link or content abuse, scraping,
enumeration, credential stuffing, resource exhaustion, referral or promo fraud. Controls: rate limits,
quotas, proof of work or CAPTCHA at signup where justified, reputation and review queues, reporting
and takedown paths, anomaly alerts, and cost caps for expensive operations. Random identifiers reduce
guessing but are not access control.

## 9. Supply chain and operations

Pin and scan dependencies, build in a controlled pipeline, sign artifacts, use minimal base images,
patch on a schedule, and keep an audit log of administrative actions, stored where administrators
cannot edit it. Prepare an incident path: who is paged, how to rotate credentials, how to notify users.

## 10. Security checklist for the answer

Trust boundaries drawn; authentication and token lifetime stated; object-level authorization stated;
validation and limits stated; secrets approach; data classes with retention; abuse cases with controls;
logging and audit; named residual risks.
