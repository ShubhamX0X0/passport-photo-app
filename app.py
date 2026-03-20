from flask import Flask, request, render_template, send_file
from PIL import Image, ImageOps
from io import BytesIO
import requests
import cloudinary
import cloudinary.uploader
import cloudinary.utils
import os
import cv2
import numpy as np

app = Flask(__name__)

REMOVE_BG_API_KEY = os.getenv("REMOVE_BG_API_KEY")

cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
)


@app.route("/")
def index():
    return render_template("index.html")


def auto_crop_face(image):
    # Convert PIL to OpenCV format
    img = np.array(image)
    gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)

    # Load face detector
    face_cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )

    faces = face_cascade.detectMultiScale(gray, 1.3, 5)

    if len(faces) == 0:
        return image  # no face → return original

    # Take first face
    (x, y, w, h) = faces[0]

    # Expand crop area (important for passport)
    padding_x = int(w * 0.5)
    padding_y = int(h * 0.7)

    x1 = max(0, x - padding_x)
    y1 = max(0, y - padding_y)
    x2 = min(img.shape[1], x + w + padding_x)
    y2 = min(img.shape[0], y + h + padding_y)

    cropped = img[y1:y2, x1:x2]

    return Image.fromarray(cropped)

@app.route("/process", methods=["POST"])
def process():
    print("PROCESS FUNCTION CALLED")

    # Layout settings
    passport_width = int(request.form.get("width", 390))
    passport_height = int(request.form.get("height", 480))
    border = int(request.form.get("border", 2))
    spacing = int(request.form.get("spacing", 10))
    margin_x = 10
    margin_y = 10
    horizontal_gap = 10
    a4_w, a4_h = 2480, 3508

    # ✅ Background color
    bg_color = request.form.get("bg_color", "white")

    # Collect images
    images_data = []
    i = 0
    while f"image_{i}" in request.files:
        file = request.files[f"image_{i}"]
        copies = int(request.form.get(f"copies_{i}", 6))
        images_data.append((file.read(), copies))
        i += 1

    if not images_data and "image" in request.files:
        file = request.files["image"]
        copies = int(request.form.get("copies", 6))
        images_data.append((file.read(), copies))

    if not images_data:
        return "No image uploaded", 400

    # Process images
    passport_images = []

    for img_bytes, copies in images_data:
        try:
            img = Image.open(BytesIO(img_bytes))
            img = auto_crop_face(img)

            # Handle transparency
            if img.mode in ("RGBA", "LA"):
                background = Image.new("RGB", img.size, bg_color)
                background.paste(img, mask=img.split()[-1])
                img = background
            else:
                img = img.convert("RGB")

            # Resize + border
            img = img.resize((passport_width, passport_height), Image.LANCZOS)
            img = ImageOps.expand(img, border=border, fill="black")

            passport_images.append((img, copies))

        except Exception as e:
            print("ERROR:", str(e))
            return {"error": "processing_failed"}, 500

    paste_w = passport_width + 2 * border
    paste_h = passport_height + 2 * border

    # ✅ CALCULATE CENTER GRID
    photos_per_row = (a4_w - 2 * margin_x) // (paste_w + horizontal_gap)
    total_row_width = photos_per_row * paste_w + (photos_per_row - 1) * horizontal_gap
    start_x = (a4_w - total_row_width) // 2

    # Create pages
    pages = []
    current_page = Image.new("RGB", (a4_w, a4_h), bg_color)
    x, y = start_x, margin_y

    def new_page():
        nonlocal current_page, x, y
        pages.append(current_page)
        current_page = Image.new("RGB", (a4_w, a4_h), bg_color)
        x, y = start_x, margin_y

    for passport_img, copies in passport_images:
        for _ in range(copies):

            # Move to next row
            if x + paste_w > a4_w:
                x = start_x
                y += paste_h + spacing

            # Move to next page
            if y + paste_h > a4_h - margin_y:
                new_page()

            current_page.paste(passport_img, (x, y))
            x += paste_w + horizontal_gap

    pages.append(current_page)

    # Export PDF
    output = BytesIO()

    if len(pages) == 1:
        pages[0].save(output, format="PDF", dpi=(300, 300))
    else:
        pages[0].save(
            output,
            format="PDF",
            dpi=(300, 300),
            save_all=True,
            append_images=pages[1:]
        )

    output.seek(0)

    return send_file(
        output,
        mimetype="application/pdf",
        as_attachment=True,
        download_name="passport-sheet.pdf"
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)