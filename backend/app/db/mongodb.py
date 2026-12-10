"""Async MongoDB Atlas & Motor database initialization, schema validation, and indexing."""

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING, TEXT
from pymongo.errors import CollectionInvalid, OperationFailure
from pymongo.server_api import ServerApi

from app.core.config import get_settings
from app.db.schemas import COLLECTION_VALIDATORS


class MongoDBConnection:
    client: AsyncIOMotorClient | None = None
    db: AsyncIOMotorDatabase | None = None


mongo = MongoDBConnection()


async def connect_to_mongo() -> None:
    """Connect to MongoDB / MongoDB Atlas using Motor and ensure validators & indexes exist."""
    settings = get_settings()
    client_kwargs = {
        "serverSelectionTimeoutMS": 5000,
        "connectTimeoutMS": 10000,
        "maxPoolSize": 50,
        "minPoolSize": 5,
        "retryWrites": True,
        "w": "majority",
    }
    if settings.mongodb_uri.startswith("mongodb+srv://"):
        client_kwargs["server_api"] = ServerApi("1")

    mongo.client = AsyncIOMotorClient(settings.mongodb_uri, **client_kwargs)
    mongo.db = mongo.client[settings.mongodb_db_name]

    await ensure_collections_and_validators(mongo.db)
    await create_indexes(mongo.db)


async def close_mongo_connection() -> None:
    if mongo.client is not None:
        mongo.client.close()
        mongo.client = None
        mongo.db = None


def get_database() -> AsyncIOMotorDatabase:
    if mongo.db is None:
        raise RuntimeError("MongoDB database connection has not been initialized.")
    return mongo.db


async def ensure_collections_and_validators(db: AsyncIOMotorDatabase) -> None:
    """Create all 6 collections and apply $jsonSchema validation rules."""
    existing_names = set(await db.list_collection_names())
    for collection_name, validator in COLLECTION_VALIDATORS.items():
        if collection_name not in existing_names:
            try:
                await db.create_collection(
                    collection_name,
                    validator=validator,
                    validationLevel="moderate",
                    validationAction="error",
                )
            except CollectionInvalid:
                pass
        else:
            try:
                await db.command(
                    {
                        "collMod": collection_name,
                        "validator": validator,
                        "validationLevel": "moderate",
                        "validationAction": "error",
                    }
                )
            except OperationFailure:
                # Skip if connected user lacks collMod privilege on managed Atlas tiers
                pass


async def create_indexes(db: AsyncIOMotorDatabase) -> None:
    """Create unique, compound, and full-text search indexes across all 6 collections."""
    # 1. Users: unique email + role lookup
    await db.users.create_index([("email", ASCENDING)], unique=True, name="uniq_users_email")
    await db.users.create_index([("role", ASCENDING)], name="idx_users_role")

    # 2. Items: unique report code, feed filters, owner lookup, and full-text search index
    await db.items.create_index([("reportCode", ASCENDING)], unique=True, name="uniq_items_report_code")
    await db.items.create_index(
        [("type", ASCENDING), ("status", ASCENDING), ("category", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_items_feed_filter",
    )
    await db.items.create_index([("userId", ASCENDING), ("createdAt", DESCENDING)], name="idx_items_owner")
    await db.items.create_index([("reportedBy", ASCENDING), ("createdAt", DESCENDING)], name="idx_items_reported_by")
    await db.items.create_index(
        [("location", ASCENDING), ("date", DESCENDING)],
        name="idx_items_location_date",
    )
    await db.items.create_index(
        [("itemName", TEXT), ("description", TEXT), ("location", TEXT), ("category", TEXT)],
        weights={"itemName": 10, "location": 5, "category": 3, "description": 2},
        name="txt_items_search",
    )

    # 3. Matches: unique compound index prevents duplicate (lostItemId, foundItemId) matches
    await db.matches.create_index(
        [("lostItemId", ASCENDING), ("foundItemId", ASCENDING)],
        unique=True,
        name="uniq_matches_lost_found_pair",
    )
    await db.matches.create_index(
        [("overallMatchScore", DESCENDING), ("status", ASCENDING)],
        name="idx_matches_score_status",
    )

    # 4. Claims: prevent duplicate claims by the same user on the same match + admin review queue index
    await db.claims.create_index([("claimCode", ASCENDING)], unique=True, name="uniq_claims_code")
    await db.claims.create_index(
        [("matchId", ASCENDING), ("userId", ASCENDING)],
        unique=True,
        name="uniq_claims_match_user",
    )
    await db.claims.create_index(
        [("adminReviewStatus", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_claims_admin_queue",
    )
    await db.claims.create_index(
        [("claimantId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_claims_claimant",
    )

    # 5. Notifications: fast unread query per user + duplicate prevention partial unique index
    await db.notifications.create_index(
        [("userId", ASCENDING), ("isRead", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_notifications_user_unread",
    )
    await db.notifications.create_index(
        [("userId", ASCENDING), ("dedupeKey", ASCENDING)],
        unique=True,
        partialFilterExpression={"dedupeKey": {"$type": "string"}},
        name="uniq_notifications_user_dedupe",
    )

    # 5b. FCM Device Tokens: unique per (userId, token)
    await db.device_tokens.create_index(
        [("userId", ASCENDING), ("token", ASCENDING)],
        unique=True,
        name="uniq_device_tokens_user_token",
    )

    # 6. Recovery Records: unique per recovered item + owner/admin audit lookup
    await db.recovery_records.create_index(
        [("recoveryCode", ASCENDING)], unique=True, name="uniq_recovery_code"
    )
    await db.recovery_records.create_index(
        [("itemId", ASCENDING)], unique=True, name="uniq_recovery_item"
    )
    await db.recovery_records.create_index(
        [("verifiedOwnerId", ASCENDING), ("recoveryTimestamp", DESCENDING)],
        name="idx_recovery_owner",
    )
    await db.recovery_records.create_index(
        [("handoverStatus", ASCENDING), ("recoveryTimestamp", DESCENDING)],
        name="idx_recovery_handover_status",
    )

    # 7. Revoked JWT Blocklist: automatic TTL cleanup once tokens expire
    await db.revoked_tokens.create_index([("jti", ASCENDING)], unique=True, name="uniq_revoked_jti")
    await db.revoked_tokens.create_index(
        [("expiresAt", ASCENDING)],
        expireAfterSeconds=0,
        name="ttl_revoked_tokens_expiry",
    )

    # 8. Image Analyses: lookup by item or uploading user
    await db.image_analyses.create_index(
        [("itemId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_image_analyses_item",
    )
    await db.image_analyses.create_index(
        [("userId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_image_analyses_user",
    )

    # 9. LangGraph Multi-Agent Workflow Runs: unique thread lookup + admin queue ordering
    await db.agent_workflows.create_index(
        [("threadId", ASCENDING)], unique=True, name="uniq_agent_workflows_thread"
    )
    await db.agent_workflows.create_index(
        [("status", ASCENDING), ("updatedAt", DESCENDING)],
        name="idx_agent_workflows_status_updated",
    )

    # 10. CLIP Image Embeddings & Similarity Audit Runs
    await db.image_embeddings.create_index(
        [("itemId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_image_embeddings_item",
    )
    await db.image_embeddings.create_index(
        [("userId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_image_embeddings_user",
    )
    await db.similarity_runs.create_index(
        [("userId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_similarity_runs_user",
    )

    # 11. Sentence Transformers Text Embeddings & Match Runs
    await db.text_embeddings.create_index(
        [("itemId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_text_embeddings_item",
    )
    await db.text_embeddings.create_index(
        [("userId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_text_embeddings_user",
    )
    await db.text_match_runs.create_index(
        [("userId", ASCENDING), ("createdAt", DESCENDING)],
        name="idx_text_match_runs_user",
    )
