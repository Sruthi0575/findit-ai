"""MongoDB $jsonSchema collection validators and Atlas Search / Vector Search index specs."""

from typing import Any

USERS_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["fullName", "email", "passwordHash", "role", "createdAt"],
        "properties": {
            "fullName": {"bsonType": "string", "minLength": 2, "maxLength": 120},
            "email": {"bsonType": "string", "minLength": 5, "maxLength": 160},
            "passwordHash": {"bsonType": "string", "minLength": 20},
            "role": {"enum": ["student", "admin"]},
            "campusId": {"bsonType": "string"},
            "department": {"bsonType": "string"},
            "phone": {"bsonType": "string"},
            "createdAt": {"bsonType": "string"},
        },
    }
}

ITEMS_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "reportCode",
            "userId",
            "type",
            "itemName",
            "description",
            "category",
            "location",
            "date",
            "time",
            "status",
            "createdAt",
        ],
        "properties": {
            "reportCode": {"bsonType": "string"},
            "userId": {"bsonType": "objectId"},
            "reportedBy": {"bsonType": "string"},
            "type": {"enum": ["lost", "found"]},
            "itemName": {"bsonType": "string", "minLength": 2, "maxLength": 140},
            "description": {"bsonType": "string", "minLength": 10, "maxLength": 1500},
            "category": {
                "enum": [
                    "Electronics",
                    "ID Cards & Keys",
                    "Bags & Backpacks",
                    "Books & Notes",
                    "Clothing & Accessories",
                    "Water Bottles & Gear",
                    "Other",
                ]
            },
            "imageUrl": {"bsonType": ["string", "null"]},
            "imageMimeType": {"bsonType": ["string", "null"]},
            "visualIntelligence": {"bsonType": ["object", "null"]},
            "imageRecognitionFeatures": {"bsonType": ["object", "null"]},
            "imageEmbedding": {
                "bsonType": ["array", "null"],
                "items": {"bsonType": ["double", "int"]},
            },
            "textEmbedding": {
                "bsonType": ["array", "null"],
                "items": {"bsonType": ["double", "int"]},
            },
            "location": {"bsonType": "string"},
            "dropoffLocation": {"bsonType": ["string", "null"]},
            "date": {"bsonType": "string"},
            "time": {"bsonType": "string"},
            "hiddenDetail": {"bsonType": ["string", "null"]},
            "status": {"enum": ["open", "matched", "claim_pending", "recovered"]},
            "createdAt": {"bsonType": "string"},
            "updatedAt": {"bsonType": "string"},
        },
    }
}

MATCHES_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "lostItemId",
            "foundItemId",
            "imageSimilarityScore",
            "textSimilarityScore",
            "locationScore",
            "dateSimilarityScore",
            "overallMatchScore",
            "status",
            "createdAt",
        ],
        "properties": {
            "lostItemId": {"bsonType": "objectId"},
            "foundItemId": {"bsonType": "objectId"},
            "imageSimilarityScore": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "textSimilarityScore": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "locationScore": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "dateSimilarityScore": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "overallMatchScore": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "matchPercentage": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "visualScore": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "contextScore": {"bsonType": ["int", "double"], "minimum": 0, "maximum": 100},
            "matchedAttributes": {"bsonType": "array", "items": {"bsonType": "string"}},
            "agentReasoning": {"bsonType": "string"},
            "status": {"enum": ["suggested", "claim_initiated", "resolved", "dismissed"]},
            "createdAt": {"bsonType": "string"},
        },
    }
}

CLAIMS_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "claimCode",
            "userId",
            "matchId",
            "lostItemId",
            "foundItemId",
            "questions",
            "verificationStatus",
            "adminReviewStatus",
            "status",
            "createdAt",
        ],
        "properties": {
            "claimCode": {"bsonType": "string"},
            "userId": {"bsonType": "objectId"},
            "matchId": {"bsonType": "objectId"},
            "lostItemId": {"bsonType": "objectId"},
            "foundItemId": {"bsonType": "objectId"},
            "questions": {
                "bsonType": "array",
                "items": {
                    "bsonType": "object",
                    "required": ["id", "question", "answer"],
                    "properties": {
                        "id": {"bsonType": "string"},
                        "question": {"bsonType": "string"},
                        "answer": {"bsonType": "string"},
                    },
                },
            },
            "aiConfidence": {"bsonType": ["int", "double", "null"]},
            "aiAssessment": {"bsonType": ["string", "null"]},
            "verificationStatus": {"enum": ["pending_answers", "submitted", "verified", "failed"]},
            "adminReviewStatus": {"enum": ["pending", "approved", "rejected"]},
            "status": {"enum": ["awaiting_answers", "pending_review", "approved", "rejected"]},
            "adminNote": {"bsonType": ["string", "null"]},
            "reviewedBy": {"bsonType": ["string", "null"]},
            "reviewedAt": {"bsonType": ["string", "null"]},
            "createdAt": {"bsonType": "string"},
            "updatedAt": {"bsonType": "string"},
        },
    }
}

NOTIFICATIONS_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["userId", "title", "message", "isRead", "createdAt"],
        "properties": {
            "userId": {"bsonType": "objectId"},
            "type": {"bsonType": "string"},
            "title": {"bsonType": "string"},
            "message": {"bsonType": "string"},
            "link": {"bsonType": "string"},
            "isRead": {"bsonType": "bool"},
            "createdAt": {"bsonType": "string"},
        },
    }
}

RECOVERY_RECORDS_VALIDATOR: dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "recoveryCode",
            "itemId",
            "verifiedOwnerId",
            "adminId",
            "handoverStatus",
            "recoveryTimestamp",
        ],
        "properties": {
            "recoveryCode": {"bsonType": "string"},
            "itemId": {"bsonType": "objectId"},
            "claimId": {"bsonType": ["objectId", "null"]},
            "verifiedOwnerId": {"bsonType": "objectId"},
            "adminId": {"bsonType": "objectId"},
            "handoverStatus": {"enum": ["scheduled", "ready_for_pickup", "handed_over", "archived"]},
            "handoverLocation": {"bsonType": "string"},
            "notes": {"bsonType": ["string", "null"]},
            "recoveryTimestamp": {"bsonType": "string"},
            "updatedAt": {"bsonType": "string"},
        },
    }
}

COLLECTION_VALIDATORS: dict[str, dict[str, Any]] = {
    "users": USERS_VALIDATOR,
    "items": ITEMS_VALIDATOR,
    "matches": MATCHES_VALIDATOR,
    "claims": CLAIMS_VALIDATOR,
    "notifications": NOTIFICATIONS_VALIDATOR,
    "recovery_records": RECOVERY_RECORDS_VALIDATOR,
}

# MongoDB Atlas Vector Search Index definition (for items.imageEmbedding and items.textEmbedding)
ATLAS_VECTOR_SEARCH_INDEX: dict[str, Any] = {
    "name": "items_multimodal_vector_index",
    "type": "vectorSearch",
    "definition": {
        "fields": [
            {
                "type": "vector",
                "path": "imageEmbedding",
                "numDimensions": 512,
                "similarity": "cosine",
            },
            {
                "type": "vector",
                "path": "textEmbedding",
                "numDimensions": 384,
                "similarity": "cosine",
            },
            {"type": "filter", "path": "type"},
            {"type": "filter", "path": "category"},
            {"type": "filter", "path": "status"},
        ]
    },
}
