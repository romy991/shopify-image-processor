# Shopify Image Processor

Automatically processes product images uploaded to Shopify:
- White background → removes bg, centers product, 2000×2000 transparent PNG
- Lifestyle photo → resizes to fill 2000×2000

## Setup

### 1. Deploy to Railway
1. Push this repo to GitHub
2. Go to railway.com → New Project → Deploy from GitHub
3. Select this repo
4. Add environment variables (see below)

### 2. Environment Variables
Set these in Railway dashboard → Variables:

| Variable | Description |
|---|---|
| `SHOPIFY_STORE` | Your store URL e.g. `mystore.myshopify.com` |
| `SHOPIFY_ACCESS_TOKEN` | From Shopify Partners app |
| `SHOPIFY_SECRET` | Webhook secret from Shopify |

### 3. Create Shopify App
1. Go to partners.shopify.com
2. Create app → Custom app
3. Add webhook: Products / Update → point to `https://YOUR-RAILWAY-URL/webhook/product-image`
4. Copy Access Token and Secret to Railway variables

### 4. Done!
Every time you upload a product image in Shopify, it gets automatically processed.
