"""Storage module for MongoDB client."""

try:
    from MetaTraderProcesses.storage.mongodb_client import MongoDBClient
except ModuleNotFoundError:
    from storage.mongodb_client import MongoDBClient

__all__ = ["MongoDBClient"]

