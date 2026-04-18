import os
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Set

import boto3
from botocore.exceptions import BotoCoreError, ClientError
import jwt
from flask import Flask, g, jsonify, render_template, request
from werkzeug.utils import secure_filename

app = Flask(__name__)

# Configuration
app.config["MAX_CONTENT_LENGTH"] = int(
    os.getenv("MAX_CONTENT_LENGTH", 16 * 1024 * 1024)
)
S3_BUCKET = os.getenv("S3_BUCKET_NAME", "my-file-storage-app-123")
AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
PRESIGNED_URL_EXPIRY = int(os.getenv("PRESIGNED_URL_EXPIRY", "3600"))
JWT_SECRET = os.getenv("JWT_SECRET", "change-this-secret-in-production")
JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "12"))
DEMO_USERS_RAW = os.getenv("DEMO_USERS", "demo:demo123")
ALLOWED_EXTENSIONS: Set[str] = set(
    os.getenv("ALLOWED_EXTENSIONS", "png,jpg,jpeg,pdf").lower().split(",")
)

s3 = boto3.client("s3", region_name=AWS_REGION)


def allowed_file(filename: str) -> bool:
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def parse_demo_users(raw_users: str) -> dict[str, str]:
    users: dict[str, str] = {}
    for pair in raw_users.split(","):
        pair = pair.strip()
        if ":" not in pair:
            continue
        username, password = pair.split(":", 1)
        if username and password:
            users[username.strip()] = password.strip()
    return users


USERS = parse_demo_users(DEMO_USERS_RAW)


def build_user_key(user_id: str, filename: str) -> str:
    return f"{user_id}/{filename}"


def require_auth(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            return jsonify({"error": "Missing or invalid bearer token"}), 401

        token = auth_header.split(" ", 1)[1].strip()
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        except jwt.PyJWTError:
            return jsonify({"error": "Invalid or expired token"}), 401

        user_id = payload.get("sub")
        if not user_id:
            return jsonify({"error": "Invalid token payload"}), 401

        g.user_id = user_id
        return view_func(*args, **kwargs)

    return wrapped


@app.errorhandler(413)
def too_large(_error):
    return jsonify({"error": "File too large. Max size is 16MB."}), 413


@app.route("/auth/login", methods=["POST"])
def login():
    payload = request.get_json(silent=True) or {}
    username = (payload.get("username") or "").strip()
    password = payload.get("password") or ""

    if USERS.get(username) != password:
        return jsonify({"error": "Invalid username or password"}), 401

    expires_at = datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRY_HOURS)
    token = jwt.encode(
        {"sub": username, "exp": expires_at},
        JWT_SECRET,
        algorithm="HS256",
    )
    return jsonify(
        {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in_seconds": JWT_EXPIRY_HOURS * 3600,
            "user_id": username,
        }
    )


@app.route("/", methods=["GET"])
def home():
    return render_template("index.html")


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "bucket": S3_BUCKET, "region": AWS_REGION})


@app.route("/upload", methods=["POST"])
@require_auth
def upload_file():
    if "file" not in request.files:
        return jsonify({"error": "No file field in request"}), 400

    file = request.files["file"]
    if not file or file.filename == "":
        return jsonify({"error": "No file selected"}), 400

    filename = secure_filename(file.filename)
    if not allowed_file(filename):
        return (
            jsonify(
                {
                    "error": "Unsupported file type",
                    "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
                }
            ),
            400,
        )

    try:
        object_key = build_user_key(g.user_id, filename)
        s3.upload_fileobj(
            file,
            S3_BUCKET,
            object_key,
            ExtraArgs={"ContentType": file.content_type or "application/octet-stream"},
        )
        return (
            jsonify(
                {
                    "message": "File uploaded successfully",
                    "filename": filename,
                    "object_key": object_key,
                    "user_id": g.user_id,
                }
            ),
            201,
        )
    except (BotoCoreError, ClientError) as exc:
        return jsonify({"error": "Upload failed", "details": str(exc)}), 500


@app.route("/upload-url", methods=["POST"])
@require_auth
def create_upload_url():
    payload = request.get_json(silent=True) or {}
    raw_filename = payload.get("filename", "")
    content_type = payload.get("content_type", "application/octet-stream")

    safe_name = secure_filename(raw_filename)
    if not safe_name:
        return jsonify({"error": "filename is required"}), 400

    if not allowed_file(safe_name):
        return (
            jsonify(
                {
                    "error": "Unsupported file type",
                    "allowed_extensions": sorted(ALLOWED_EXTENSIONS),
                }
            ),
            400,
        )

    try:
        object_key = build_user_key(g.user_id, safe_name)
        upload_url = s3.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": S3_BUCKET,
                "Key": object_key,
                "ContentType": content_type,
            },
            ExpiresIn=PRESIGNED_URL_EXPIRY,
        )
        return jsonify(
            {
                "filename": safe_name,
                "object_key": object_key,
                "upload_url": upload_url,
                "method": "PUT",
                "required_headers": {"Content-Type": content_type},
                "expires_in_seconds": PRESIGNED_URL_EXPIRY,
                "user_id": g.user_id,
            }
        )
    except (BotoCoreError, ClientError) as exc:
        return jsonify({"error": "Could not generate upload link", "details": str(exc)}), 500


@app.route("/download/<path:filename>", methods=["GET"])
@require_auth
def download_file(filename: str):
    safe_name = secure_filename(filename)
    if not safe_name:
        return jsonify({"error": "Invalid filename"}), 400

    try:
        object_key = build_user_key(g.user_id, safe_name)
        url = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": S3_BUCKET, "Key": object_key},
            ExpiresIn=PRESIGNED_URL_EXPIRY,
        )
        return jsonify(
            {
                "filename": safe_name,
                "object_key": object_key,
                "download_url": url,
                "expires_in_seconds": PRESIGNED_URL_EXPIRY,
                "user_id": g.user_id,
            }
        )
    except (BotoCoreError, ClientError) as exc:
        return jsonify({"error": "Could not generate download link", "details": str(exc)}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
