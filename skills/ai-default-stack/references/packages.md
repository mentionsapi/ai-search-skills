# Package to product map

`default_stack.py` reads the table below to turn the packages an AI answer installs or imports into
product names. Add rows for your own product and competitors (or pass `--package pkg=Product`).
Matching is exact on the package name, after removing a version suffix (`resend@4` -> `resend`).
Unlisted packages are matched by name: a package containing a product or competitor name
(`resend-go`, `@clerk/nextjs`) counts for that product. Packages in the "glue" list are ignored.

| package | ecosystem | product |
|---|---|---|
| resend | npm/pypi | Resend |
| github.com/resend/resend-go | go | Resend |
| postmark | npm/pypi | Postmark |
| postmarker | pypi | Postmark |
| github.com/keighl/postmark | go | Postmark |
| @sendgrid/mail | npm | SendGrid |
| sendgrid | pypi | SendGrid |
| github.com/sendgrid/sendgrid-go | go | SendGrid |
| mailgun.js | npm | Mailgun |
| mailgun | npm/pypi | Mailgun |
| github.com/mailgun/mailgun-go | go | Mailgun |
| @aws-sdk/client-ses | npm | Amazon SES |
| @aws-sdk/client-sesv2 | npm | Amazon SES |
| nodemailer | npm | Nodemailer (SMTP) |
| @react-email/components | npm | React Email |
| react-email | npm | React Email |
| loops | npm | Loops |
| mailersend | npm/pypi | MailerSend |
| @getbrevo/brevo | npm | Brevo |
| sib-api-v3-sdk | npm | Brevo |
| sparkpost | npm | SparkPost |
| @plunk/node | npm | Plunk |
| next-auth | npm | Auth.js (NextAuth) |
| @auth/core | npm | Auth.js (NextAuth) |
| @auth/prisma-adapter | npm | Auth.js (NextAuth) |
| better-auth | npm | Better Auth |
| @clerk/nextjs | npm | Clerk |
| @clerk/clerk-react | npm | Clerk |
| @clerk/express | npm | Clerk |
| @auth0/nextjs-auth0 | npm | Auth0 |
| auth0 | npm/pypi | Auth0 |
| @kinde-oss/kinde-auth-nextjs | npm | Kinde |
| @workos-inc/node | npm | WorkOS |
| @workos-inc/authkit-nextjs | npm | WorkOS |
| @stackframe/stack | npm | Stack Auth |
| lucia | npm | Lucia |
| passport | npm | Passport.js |
| @supabase/supabase-js | npm | Supabase |
| @supabase/ssr | npm | Supabase |
| supabase | pypi | Supabase |
| firebase | npm | Firebase |
| firebase-admin | npm/pypi | Firebase |
| stripe | npm/pypi | Stripe |
| @stripe/stripe-js | npm | Stripe |
| @stripe/react-stripe-js | npm | Stripe |
| github.com/stripe/stripe-go | go | Stripe |
| @lemonsqueezy/lemonsqueezy.js | npm | Lemon Squeezy |
| @paddle/paddle-node-sdk | npm | Paddle |
| @paddle/paddle-js | npm | Paddle |
| @polar-sh/sdk | npm | Polar |
| @paypal/react-paypal-js | npm | PayPal |
| @paypal/checkout-server-sdk | npm | PayPal |
| braintree | npm/pypi | Braintree |
| razorpay | npm/pypi | Razorpay |
| square | npm | Square |
| @prisma/client | npm | Prisma |
| prisma | npm | Prisma |
| drizzle-orm | npm | Drizzle ORM |
| @neondatabase/serverless | npm | Neon |
| @planetscale/database | npm | PlanetScale |
| @vercel/postgres | npm | Vercel Postgres |
| @libsql/client | npm | Turso |
| mongoose | npm | MongoDB |
| mongodb | npm | MongoDB |
| pymongo | pypi | MongoDB |
| convex | npm | Convex |
| @upstash/redis | npm | Upstash |
| ioredis | npm | Redis |
| redis | npm/pypi | Redis |
| pg | npm | PostgreSQL |
| psycopg | pypi | PostgreSQL |
| psycopg2-binary | pypi | PostgreSQL |
| sqlalchemy | pypi | SQLAlchemy |
| @aws-sdk/client-s3 | npm | Amazon S3 |
| boto3 | pypi | AWS SDK |
| uploadthing | npm | UploadThing |
| @vercel/blob | npm | Vercel Blob |
| cloudinary | npm/pypi | Cloudinary |
| posthog-js | npm | PostHog |
| posthog-node | npm | PostHog |
| posthog | pypi | PostHog |
| @vercel/analytics | npm | Vercel Analytics |
| mixpanel-browser | npm | Mixpanel |
| @amplitude/analytics-browser | npm | Amplitude |
| @sentry/nextjs | npm | Sentry |
| @sentry/node | npm | Sentry |
| sentry-sdk | pypi | Sentry |
| algoliasearch | npm/pypi | Algolia |
| meilisearch | npm/pypi | Meilisearch |
| typesense | npm/pypi | Typesense |
| twilio | npm/pypi | Twilio |
| inngest | npm/pypi | Inngest |
| @trigger.dev/sdk | npm | Trigger.dev |
| bullmq | npm | BullMQ |
| openai | npm/pypi | OpenAI |
| @anthropic-ai/sdk | npm | Anthropic |
| anthropic | pypi | Anthropic |
| ai | npm | Vercel AI SDK |
| langchain | npm/pypi | LangChain |
| @pinecone-database/pinecone | npm | Pinecone |
| pinecone | pypi | Pinecone |
| @liveblocks/react | npm | Liveblocks |
| pusher | npm/pypi | Pusher |
| ably | npm/pypi | Ably |

## Glue packages (ignored)

Frameworks, runtimes and helpers that say nothing about which product was picked:

react, react-dom, next, typescript, @types/node, @types/react, dotenv, python-dotenv, zod, express,
fastapi, uvicorn, flask, django, axios, node-fetch, requests, httpx, tsx, ts-node, vite, tailwindcss,
eslint, prettier, jsonwebtoken, bcrypt, bcryptjs, cors, body-parser, pydantic, jinja2, react-hook-form,
@hookform/resolvers, swr, @tanstack/react-query, nanoid, uuid, date-fns, clsx
