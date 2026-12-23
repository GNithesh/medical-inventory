"""Where audit events are kept.

AuditRepository is the abstraction. The rest of the code never imports pymongo,
so the store can be swapped with the AUDIT_REPOSITORY setting.
"""

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from functools import lru_cache

from django.conf import settings
from django.utils.module_loading import import_string
from pymongo import DESCENDING, MongoClient, UpdateOne
from pymongo.errors import PyMongoError


class AuditStoreError(Exception):
    """The audit store could not be reached or refused the operation."""


class AuditRepository(ABC):
    """An append-only event store. There is no update or delete on purpose."""

    @abstractmethod
    def append(self, events):
        """Store events. Storing the same event twice must have no effect."""

    @abstractmethod
    def search(self, *, filters, offset, limit):
        """Return (total, events), newest first."""

    @abstractmethod
    def ping(self):
        """Raise AuditStoreError if the store is unavailable."""


class MongoAuditRepository(AuditRepository):
    def __init__(self, uri=None, database=None):
        self._client = MongoClient(
            uri or settings.MONGO_URI,
            serverSelectionTimeoutMS=settings.MONGO_TIMEOUT_MS,
            connectTimeoutMS=settings.MONGO_TIMEOUT_MS,
            tz_aware=True,
            tzinfo=timezone.utc,
        )
        self._events = self._client[database or settings.MONGO_DB]["events"]
        self._indexed = False

    def append(self, events):
        writes = []
        for event in events:
            document = {key: value for key, value in event.items() if key != "id"}
            document["timestamp"] = datetime.fromisoformat(document["timestamp"])
            # $setOnInsert leaves an event that is already stored untouched.
            writes.append(UpdateOne({"_id": event["id"]}, {"$setOnInsert": document}, upsert=True))
        if not writes:
            return
        try:
            self._ensure_indexes()
            self._events.bulk_write(writes)
        except PyMongoError as error:
            raise AuditStoreError(str(error)) from error

    def search(self, *, filters, offset, limit):
        query = self._build_query(filters)
        try:
            total = self._events.count_documents(query)
            found = list(
                self._events.find(query)
                .sort([("timestamp", DESCENDING), ("_id", DESCENDING)])
                .skip(offset)
                .limit(limit)
            )
        except PyMongoError as error:
            raise AuditStoreError(str(error)) from error
        for event in found:
            event["id"] = event.pop("_id")
        return total, found

    def ping(self):
        try:
            self._client.admin.command("ping")
        except PyMongoError as error:
            raise AuditStoreError(str(error)) from error

    @staticmethod
    def _build_query(filters):
        query = {}
        for key, field in {
            "username": "actor.username",
            "action": "action",
            "entity_type": "entity.type",
            "entity_id": "entity.id",
        }.items():
            if filters.get(key):
                query[field] = filters[key]
        period = {}
        if filters.get("since"):
            period["$gte"] = filters["since"]
        if filters.get("until"):
            period["$lt"] = filters["until"]
        if period:
            query["timestamp"] = period
        return query

    def _ensure_indexes(self):
        if self._indexed:
            return
        self._events.create_index([("timestamp", DESCENDING)])
        self._events.create_index([("actor.username", 1), ("timestamp", DESCENDING)])
        self._events.create_index(
            [("entity.type", 1), ("entity.id", 1), ("timestamp", DESCENDING)]
        )
        self._indexed = True


@lru_cache(maxsize=1)
def get_repository():
    return import_string(settings.AUDIT_REPOSITORY)()
