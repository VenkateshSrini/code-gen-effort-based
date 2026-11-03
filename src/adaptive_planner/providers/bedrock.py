import asyncio
from typing import TYPE_CHECKING, cast

import boto3
from agent_framework.amazon import BedrockChatClient
from botocore.config import Config

from adaptive_planner.providers.base import Adapter, ChatClient, secret
from adaptive_planner.schemas import Provider
from adaptive_planner.settings import Settings

if TYPE_CHECKING:  # stubs are a dev dependency only
    from mypy_boto3_bedrock.type_defs import (
        InferenceProfileSummaryTypeDef,
        ListFoundationModelsResponseTypeDef,
    )


def parse_ids(
    foundation: "ListFoundationModelsResponseTypeDef",
    profiles: "list[InferenceProfileSummaryTypeDef]",
) -> list[str]:
    """Foundation model ids plus inference profile ids (newer models need a profile id)."""
    ids = [m["modelId"] for m in foundation.get("modelSummaries", [])]
    return ids + [p["inferenceProfileId"] for p in profiles]


def _list_sync(settings: Settings) -> list[str]:
    client = boto3.client(  # keys may be None: boto3 then uses the standard AWS chain
        "bedrock",
        region_name=settings.aws_region,
        aws_access_key_id=secret(settings.aws_access_key_id),
        aws_secret_access_key=secret(settings.aws_secret_access_key),
        aws_session_token=secret(settings.aws_session_token),
        config=Config(
            connect_timeout=settings.list_models_timeout_seconds,
            read_timeout=settings.list_models_timeout_seconds,
        ),
    )
    profiles: list[InferenceProfileSummaryTypeDef] = []
    for page in client.get_paginator("list_inference_profiles").paginate():
        profiles += page.get("inferenceProfileSummaries", [])
    return parse_ids(client.list_foundation_models(), profiles)


async def _list_model_ids(settings: Settings) -> list[str]:
    return await asyncio.to_thread(_list_sync, settings)


def _make_client(settings: Settings, model_id: str) -> ChatClient:
    client = BedrockChatClient(
        model=model_id,
        region=settings.aws_region,
        access_key=secret(settings.aws_access_key_id),
        secret_key=secret(settings.aws_secret_access_key),
        session_token=secret(settings.aws_session_token),
    )
    return cast(ChatClient, client)  # the class is untyped in the installed package


ADAPTER = Adapter(
    Provider.bedrock,
    True,
    ("aws_region",),
    ("aws_region", "aws_access_key_id", "aws_secret_access_key", "aws_session_token"),
    _list_model_ids,
    _make_client,
)
