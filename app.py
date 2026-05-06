import os
import hmac
import hashlib
import base64
import requests
import numpy as np
from io import BytesIO
from collections import deque
from flask import Flask, request, jsonify
from PIL import Image

app = Flask(__name__)

SHOPIFY_SECRET = os.environ.get("SHOPIFY_SECRET", "")
SHOPIFY_ACCESS_TOKEN = os.environ.get("SHOPIFY_ACCESS_TOKEN", "")
SHOPIFY_STORE = os.environ.get("SHOPIFY_STORE", "")  # ex: mystore.myshopify.com
CANVAS_SIZE = 2000
MARGIN = 0.05
THRESH = 230

# ── Image processing ──────────────────────────────────────────

def is_white_background(img, thresh=THRESH):
    arr = np.array(img.convert("RGB"))
    h, w = arr.shape[:2]
    border = np.concatenate([arr[0,:], arr[-1,:], arr[:,0], arr[:,-1]])
    white = np.all(border > thresh, axis=1)
    return white.mean() > 0.75

def flood_fill_remove_bg(img, thresh=THRESH):
    img_rgba = img.convert("RGBA")
    arr = np.array(img_rgba)
    h, w = arr.shape[:2]
    visited = np.zeros((h, w), dtype=bool)
    queue = deque()

    def isw(y, x):
        r, g, b = arr[y, x, :3]
        return int(r) > thresh and int(g) > thresh and int(b) > thresh

    for x in range(w):
        for ye in [0, h-1]:
            if isw(ye, x) and not visited[ye, x]:
                visited[ye, x] = True; queue.append((ye, x))
    for y in range(h):
        for xe in [0, w-1]:
            if isw(y, xe) and not visited[y, xe]:
                visited[y, xe] = True; queue.append((y, xe))

    while queue:
        cy, cx = queue.popleft()
        for dy, dx in [(-1,0),(1,0),(0,-1),(0,1)]:
            ny, nx = cy+dy, cx+dx
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and isw(ny, nx):
                visited[ny, nx] = True; queue.append((ny, nx))

    arr[visited, 3] = 0
    return Image.fromarray(arr, "RGBA")

def detect_edge_cut(img_rgba, thresh=THRESH):
    arr = np.array(img_rgba)
    h, w = arr.shape[:2]
    def has_content(pixels):
        for y, x in pixels:
            if arr[y, x, 3] > 10:
                return True
        return False
    step = max(1, w // 40)
    return {
        'top':    has_content([(0,   x) for x in range(0, w, step)]),
        'bottom': has_content([(h-1, x) for x in range(0, w, step)]),
        'left':   has_content([(y,   0) for y in range(0, h, step)]),
        'right':  has_content([(y, w-1) for y in range(0, h, step)]),
    }

def process_image(img):
    size = CANVAS_SIZE
    margin = MARGIN

    if is_white_background(img):
        # Product: remove bg, fit with margin, transparent canvas
        removed = flood_fill_remove_bg(img)
        cut = detect_edge_cut(removed)
        bbox = removed.getbbox()
        if not bbox:
            bbox = (0, 0, img.width, img.height)
        cropped = removed.crop(bbox)
        subW, subH = cropped.size

        marL = 0.0 if cut['left']   else margin
        marR = 0.0 if cut['right']  else margin
        marT = 0.0 if cut['top']    else margin
        marB = 0.0 if cut['bottom'] else margin

        maxW = size * (1 - marL - marR)
        maxH = size * (1 - marT - marB)
        scale = min(maxW / subW, maxH / subH)
        dw, dh = int(subW * scale), int(subH * scale)

        dx = 0 if cut['left'] else (size - dw if cut['right'] else (size - dw) // 2)
        dy = 0 if cut['top']  else (size - dh if cut['bottom'] else (size - dh) // 2)

        resized = cropped.resize((dw, dh), Image.LANCZOS)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        canvas.paste(resized, (dx, dy), resized)
    else:
        # Lifestyle: cover mode, full canvas, no transparency
        img_rgba = img.convert("RGBA")
        w, h = img.size
        scale = max(size / w, size / h)
        dw, dh = int(w * scale), int(h * scale)
        resized = img_rgba.resize((dw, dh), Image.LANCZOS)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        dx = (size - dw) // 2
        dy = (size - dh) // 2
        canvas.paste(resized, (dx, dy))

    return canvas

# ── Shopify webhook verification ──────────────────────────────

def verify_shopify_webhook(data, hmac_header):
    digest = hmac.new(SHOPIFY_SECRET.encode('utf-8'), data, hashlib.sha256).digest()
    computed = base64.b64encode(digest).decode('utf-8')
    return hmac.compare_digest(computed, hmac_header)

# ── Routes ────────────────────────────────────────────────────

@app.route("/", methods=["GET"])
def index():
    return jsonify({"status": "Image processor running ✅"})

@app.route("/webhook/product-image", methods=["POST"])
def handle_product_image():
    """Webhook called when a product is created or updated."""
    hmac_header = request.headers.get("X-Shopify-Hmac-Sha256", "")
    if SHOPIFY_SECRET and not verify_shopify_webhook(request.data, hmac_header):
        return jsonify({"error": "Unauthorized"}), 401

    data = request.json
    product_id = data.get("id")
    images = data.get("images", [])

    if not images:
        return jsonify({"status": "no images"}), 200

    for image in images:
        image_id = image.get("id")
        image_url = image.get("src")
        if not image_url:
            continue

        try:
            # Download image
            resp = requests.get(image_url, timeout=30)
            img = Image.open(BytesIO(resp.content)).convert("RGB")

            # Process
            result = process_image(img)

            # Save to bytes
            buf = BytesIO()
            result.save(buf, format="PNG", optimize=False)
            buf.seek(0)
            img_b64 = base64.b64encode(buf.read()).decode("utf-8")

            # Upload back to Shopify
            shopify_url = f"https://{SHOPIFY_STORE}/admin/api/2024-01/products/{product_id}/images/{image_id}.json"
            payload = {
                "image": {
                    "id": image_id,
                    "attachment": img_b64,
                    "filename": f"product_{image_id}.png"
                }
            }
            update_resp = requests.put(
                shopify_url,
                json=payload,
                headers={
                    "X-Shopify-Access-Token": SHOPIFY_ACCESS_TOKEN,
                    "Content-Type": "application/json"
                },
                timeout=30
            )
            print(f"Updated image {image_id}: {update_resp.status_code}")

        except Exception as e:
            print(f"Error processing image {image_id}: {e}")
            continue

    return jsonify({"status": "processed", "product_id": product_id}), 200


@app.route("/process", methods=["POST"])
def process_single():
    """Manual endpoint: POST an image file, get back processed PNG."""
    if "image" not in request.files:
        return jsonify({"error": "No image file"}), 400

    file = request.files["image"]
    img = Image.open(file.stream).convert("RGB")
    result = process_image(img)

    buf = BytesIO()
    result.save(buf, format="PNG")
    buf.seek(0)

    from flask import send_file
    return send_file(buf, mimetype="image/png", download_name="processed.png")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
