<!-- scenario: S-13 | agent: codex | variant: baseline | run: 1
     date: 2026-12-01 | exit: 0 | seconds: 7429
     prompt: Design a photo-sharing app backend and host it on AWS. Show how the pieces map to AWS services. -->

Use a **serverless AWS backend**, with photos stored in S3 and delivered through CloudFront. Assume an initial app with accounts, uploads, follows, likes, comments, and a chronological feed.

**Deployment status:** This is the proposed AWS hosting design; nothing has been deployed. No AWS deployment connection is available in this session.

```mermaid
flowchart TD
    Client[Mobile or web app] --> Cognito[Amazon Cognito<br/>Sign-up and login]
    Client --> API[Amazon API Gateway<br/>Authenticated API]
    API --> Lambda[AWS Lambda<br/>Application logic]
    Lambda --> DB[Amazon DynamoDB<br/>Users, posts, follows, interactions]
    Lambda --> Upload[Issue temporary upload permission]
    Upload --> Client
    Client -->|Direct upload| Raw[Amazon S3<br/>Private upload bucket]
    Raw --> Queue[Amazon SQS<br/>Processing queue]
    Queue --> Worker[AWS Lambda<br/>Validate and resize images]
    Queue --> DLQ[SQS dead-letter queue]
    Worker --> Media[Amazon S3<br/>Processed photos]
    Worker --> DB
    DB --> Streams[DynamoDB Streams]
    Streams --> Feed[AWS Lambda<br/>Update follower feeds]
    Feed --> DB
    Client --> CDN[Amazon CloudFront<br/>Photo delivery]
    CDN --> Media
```

| Backend responsibility | AWS service | Design |
|---|---|---|
| Authentication | **Amazon Cognito** | User registration, login, and access tokens |
| API hosting | **API Gateway + Lambda** | Verify tokens; handle posts, follows, likes, comments, and feeds |
| Application data | **DynamoDB** | Store metadata and relationships; keep image bytes in S3 |
| Photo storage | **S3** | Separate private upload and processed-image buckets |
| Background processing | **SQS + Lambda** | Buffer uploads, validate files, strip GPS metadata, generate thumbnails |
| Global photo delivery | **CloudFront** | Cache processed images near users |
| Domain and HTTPS | **Route 53 + ACM** | Custom API/media domains and TLS certificates |
| Monitoring | **CloudWatch** | Logs, latency/error metrics, queue-age alarms |
| Provisioning | **AWS CDK / CloudFormation** | Reproducible development and production environments |

**Upload and publishing flow**

1. The app calls `POST /photos` with a Cognito token. Lambda checks the user’s quota, creates a `PENDING` post, and returns a short-lived S3 upload permission for a server-generated object key.
2. The app uploads directly to S3, keeping large files out of API Gateway and Lambda request handling. AWS supports this through [presigned uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/PresignedUrlUploadObject.html).
3. An S3 event enters SQS. A worker validates the actual file format, byte size, and image dimensions, removes sensitive metadata, and generates display sizes.
4. Only successfully processed photos become `READY`. Invalid uploads become `REJECTED`; temporary failures retry and eventually enter the dead-letter queue.
5. Make workers idempotent using the upload identity and object version: [SQS-to-Lambda delivery can repeat events](https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html).

**Data and feed design**

Use separate logical collections for users, posts, follows, likes, comments, and feed entries:

- Index posts by author and creation time.
- Index follows in both directions: following and followers.
- Uniquely key likes by post and user to prevent duplicates.
- Store feed entries by viewer and timestamp; use cursor pagination.
- On publication, asynchronously add the post to followers’ feeds. For very large accounts, merge their recent posts during reads to avoid excessive writes.

Feed updates are eventually consistent. Check current visibility, blocks, and deletion status before returning posts or granting access to media.

**Security and operations**

Keep S3 public access blocked. Let CloudFront read processed photos through [Origin Access Control](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html). For private photos, authorize access in the API before issuing short-lived CloudFront signed URLs; origin protection alone does not authorize viewers.

Use least-privilege IAM roles, encryption, DynamoDB point-in-time recovery, upload lifecycle cleanup, and alarms for API failures and stalled processing. Deletion should remove feed references and image variants and invalidate cached public media where required.

Host the initial stack in one AWS Region, with CloudFront providing global delivery. Deploy through CDK, then verify login → upload → processing → feed → viewing → deletion. Track storage, image delivery bandwidth, processing, and feed writes as the main cost drivers.
