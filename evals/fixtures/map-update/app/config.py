import os

DEBUG = os.environ.get("DEBUG", "0") == "1"
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://repair:fx-db-pass-4471@localhost/repair")
SIGNING_SECRET = "fx-not-a-real-secret-91b7c4d2e8"
PHOTO_BUCKET = "repair-photos"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAIL_API_URL = "https://mail.example.test/v1/send"
PAYMENT_API_URL = "https://pay.example.test/v1/invoices"
CHAT_HOOK_URL = "https://chat.example.test/hooks/repairs"
