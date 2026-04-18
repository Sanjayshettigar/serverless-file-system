# Serverless File Upload & Download System

A Flask app hosted on EC2 that uploads files to Amazon S3 and returns pre-signed download URLs.

## Architecture

User -> Flask App (EC2) -> S3 Bucket  
                 ^  
            IAM Role (secure access)

## Features

- Secure file upload to private S3 bucket
- Pre-signed URL generation for downloads
- JWT login and user-scoped file access
- IAM role-based authentication (no hardcoded AWS keys)
- File type validation (`png`, `jpg`, `jpeg`, `pdf`)
- Upload size limit (default 16 MB)
- Minimal web UI + API endpoints

## Project Structure

```text
serverless-file-system/
├── app.py
├── .env.example
├── requirements.txt
├── README.md
└── templates/
    └── index.html
```

## AWS Setup

### 1) Create S3 Bucket

1. Open AWS Console -> S3 -> Create bucket
2. Bucket name example: `my-file-storage-app-123`
3. Pick your nearest region (example: `ap-south-1` for Mumbai)
4. Keep bucket private

### 2) Create IAM Role for EC2

1. Open IAM -> Roles -> Create role
2. Trusted entity: **EC2**
3. For learning: attach `AmazonS3FullAccess`
4. Name it: `FlaskS3Role`

### 3) Launch EC2

1. Launch Ubuntu instance (`t2.micro` is free-tier eligible)
2. Attach IAM role `FlaskS3Role`
3. Security Group inbound rules:
   - `22` (SSH)
   - `5000` (Flask)

## EC2 Setup

SSH into instance:

```bash
ssh -i your-key.pem ubuntu@your-public-ip
```

Install dependencies:

```bash
sudo apt update
sudo apt install python3-pip -y
pip3 install -r requirements.txt
```

Set environment variables:

```bash
export S3_BUCKET_NAME=my-file-storage-app-123
export AWS_REGION=ap-south-1
export MAX_CONTENT_LENGTH=16777216
export ALLOWED_EXTENSIONS=png,jpg,jpeg,pdf
export PRESIGNED_URL_EXPIRY=3600
export JWT_SECRET=replace-with-a-long-random-secret
export JWT_EXPIRY_HOURS=12
export DEMO_USERS=demo:demo123
```

Run app:

```bash
python3 app.py
```

Open:

`http://your-ec2-ip:5000`

## API Endpoints

- `GET /` -> Basic HTML UI
- `GET /health` -> Service health
- `POST /auth/login` -> Get JWT access token
- `POST /upload` -> Upload a file to S3 (requires JWT)
- `POST /upload-url` -> Get pre-signed upload URL (requires JWT)
- `GET /download/<filename>` -> Get a pre-signed download URL (requires JWT)

## API Testing

Login:

```bash
curl -X POST http://your-ip:5000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"demo","password":"demo123"}'
```

Set token:

```bash
TOKEN="<access_token_from_login_response>"
```

Upload:

```bash
curl -X POST -F "file=@test.jpg" http://your-ip:5000/upload \
  -H "Authorization: Bearer $TOKEN"
```

Download URL:

```bash
curl http://your-ip:5000/download/test.jpg \
  -H "Authorization: Bearer $TOKEN"
```

Direct upload URL:

```bash
curl -X POST http://your-ip:5000/upload-url \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"filename":"test.jpg","content_type":"image/jpeg"}'
```

Upload directly to S3 using returned URL:

```bash
curl -X PUT "<upload_url_from_previous_response>" \
  -H "Content-Type: image/jpeg" \
  --data-binary "@test.jpg"
```

## Pro-Level IAM Policy (Least Privilege)

Replace broad access with bucket-scoped permissions:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Action": ["s3:PutObject", "s3:GetObject"],
      "Effect": "Allow",
      "Resource": "arn:aws:s3:::your-bucket-name/*"
    }
  ]
}
```

## S3 CORS (Required for Browser Direct Upload)

Add this CORS configuration in your S3 bucket permissions:

```json
[
  {
    "AllowedHeaders": ["*"],
    "AllowedMethods": ["PUT", "GET", "HEAD"],
    "AllowedOrigins": ["http://your-ec2-ip:5000"],
    "ExposeHeaders": ["ETag"]
  }
]
```

## Common Mistakes To Avoid

- Hardcoding AWS keys in code
- Making S3 bucket public
- Skipping file validation
- Skipping error handling

## Optional Enhancements

- Store file metadata in DynamoDB
- Move to Lambda + API Gateway for full serverless
- Build drag-and-drop frontend

## Run As systemd Service (EC2)

Copy service file and start:

```bash
sudo cp deploy/flask-s3.service /etc/systemd/system/flask-s3.service
sudo systemctl daemon-reload
sudo systemctl enable flask-s3
sudo systemctl start flask-s3
sudo systemctl status flask-s3
```
