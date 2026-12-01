# Hosting models

When to read this: deciding where a system runs (static host, backend-as-a-service, PaaS, serverless,
containers, Kubernetes, virtual machines, bare metal, hybrid), or answering "what is the cheapest
or simplest way to host this".

## Contents
1. Selection rules
2. Decision matrix
3. Break-even reasoning
4. Recognized platforms beyond the big three

## 1. Selection rules

1. Start with the lowest-operations option that meets the requirements: static hosting, then PaaS
   or serverless containers.
2. Move up the control ladder only when a number or requirement forces it: steady high load that
   makes per-request pricing expensive, special networking, specialized hardware, strict residency,
   or a latency need the platform cannot meet.
3. Treat the team's operational capacity as a hard constraint. Two developers with no on-call
   rotation should not run a Kubernetes cluster without a stated reason.
4. Price staff time: a managed service premium is often cheaper than the people needed to run the
   equivalent yourself.
5. State the exit path from the chosen platform (data export, portability) in one line.

## 2. Decision matrix

| Model | Best for | Operations burden | Cost shape | Limits and risks |
| - | - | - | - | - |
| Static hosting and CDN | Marketing sites, SPAs, docs | Very low | Near zero to cheap; egress dominates | No server logic except edge functions |
| Backend-as-a-service (Firebase, Supabase, and similar) | Prototypes, small teams, standard auth and CRUD | Very low | Free tier, then per use | Vendor coupling; limited custom logic and tuning |
| Platform-as-a-service (App Service, Elastic Beanstalk, App Engine, Heroku, Render, Fly.io, Railway) | Typical web apps and APIs | Low | Per instance; simple; can be pricier at scale | Less control of networking and tuning |
| Serverless functions | Spiky load, event glue, small services | Low | Per request and duration; cheap when idle, costly when constantly busy | Cold starts, duration and payload limits, no local state |
| Serverless containers (Fargate, Container Apps, Cloud Run) | Containerized services without managing nodes | Low to medium | Per resource-second; some scale to zero | Fewer knobs than a cluster; some networking limits |
| Managed Kubernetes (EKS, AKS, GKE) | Many services, a platform team, portability, custom scheduling | Medium to high | Control plane fee plus nodes; efficient at scale | Upgrades, networking, security, and cost hygiene are real work |
| Self-managed orchestration | Strict control, on-premises, special hardware | High | Hardware or VMs plus staff time | Needs a dedicated platform team |
| Virtual machines (EC2, Azure VMs, Compute Engine, VPS providers) | Legacy apps, special needs, steady predictable load, lowest unit cost at scale | Medium to high | Cheapest per unit with commitments | You own the OS, patching, scaling, images |
| Bare metal, colocation, on-premises | Extreme steady scale, data residency, local latency | Highest | Capital cost; lowest marginal cost at very high steady use | Capacity planning, hardware failure, long lead times |
| Hybrid and multi-cloud | Regulatory need, existing assets, acquisitions | High | Duplicated tooling and egress | Lowest-common-denominator services; needs a concrete requirement |

## 3. Break-even reasoning

Serverless per-request pricing versus always-on capacity: compute the monthly cost of each from the
napkin numbers.

```text
 serverless cost = requests/month x price per request + duration charges
 reserved cost   = instances needed (with headroom) x hours x committed price
 break-even      = the request rate where the two lines cross
```

Below the crossover, prefer serverless; above it, prefer committed capacity. Use the vendor's
pricing calculator for real prices and say so. Do not state prices from memory.

## 4. Recognized platforms beyond the big three

Cloudflare (Workers, R2, KV, D1, Durable Objects, CDN and WAF); Vercel and Netlify (frontend and edge
hosting); Fly.io, Render, Railway, Heroku (PaaS); DigitalOcean, Hetzner, Linode (VPS and managed
basics); Oracle Cloud, IBM Cloud, Alibaba Cloud; Firebase and Supabase (BaaS); on-premises stacks
(VMware, OpenStack, Kubernetes). Treat vendor-specific limits and prices as volatile and flag them
"verify against vendor docs".
