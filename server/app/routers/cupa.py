"""Cupa Faraonului quiz API (ADR-066). Public, but inert unless ``CUPA_ENABLED``.

Uses its own opaque session cookie, scoped to this path: it neither reads nor grants a Braindan
session. Every response is private and uncacheable.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from ..config import Settings
from ..cupa.errors import CupaError
from ..cupa.events import GameEvents
from ..cupa.models import (
    AnswerRequest,
    EnterRequest,
    HostCommand,
    JoinRequest,
    LeaveRequest,
    ReleaseRequest,
    ResetRequest,
    Snapshot,
    StartRequest,
    StatusResponse,
)
from ..cupa.service import CupaService, GameSession
from ..dependencies import client_ip, get_settings

_NO_STORE = "no-store, private"


class _CupaRoute(APIRoute):
    """Adds ``no-store`` everywhere and renders :class:`CupaError`, without app-wide handlers."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                response = await handler(request)
            except CupaError as exc:
                response = JSONResponse(
                    {"detail": exc.message, "code": exc.code}, status_code=exc.status
                )
            response.headers.setdefault("Cache-Control", _NO_STORE)
            return response

        return handle


def get_cupa(request: Request) -> CupaService:
    return request.app.state.cupa_service


def get_events(request: Request) -> GameEvents:
    return request.app.state.cupa_events


def require_same_origin(request: Request, settings: Settings = Depends(get_settings)) -> None:
    """Refuse cross-site writes. Browsers always send ``Origin`` on a POST."""
    origin = request.headers.get("origin", "")
    if origin in settings.cors_origins and settings.environment != "production":
        return
    if not origin or urlsplit(origin).netloc != request.headers.get("host"):
        raise CupaError(403, "BAD_ORIGIN", "Cerere respinsa.")


async def require_player(
    request: Request,
    cupa: CupaService = Depends(get_cupa),
    settings: Settings = Depends(get_settings),
) -> GameSession:
    """A session obtained with the group code. Holding a seat is checked per action."""
    cupa.require_available()
    session = await cupa.session(request.cookies.get(settings.cupa_session_cookie_name))
    if session is None:
        raise CupaError(401, "NO_SESSION", "Introdu codul grupului ca sa continui.")
    return session


Cupa = Annotated[CupaService, Depends(get_cupa)]
Events = Annotated[GameEvents, Depends(get_events)]
Player = Annotated[GameSession, Depends(require_player)]

router = APIRouter(prefix="/cupa-faraonului", tags=["cupa"], route_class=_CupaRoute)
_write = [Depends(require_same_origin)]


@router.get("/status", response_model=StatusResponse)
async def status(
    request: Request, cupa: Cupa, settings: Settings = Depends(get_settings)
) -> StatusResponse:
    return await cupa.status(request.cookies.get(settings.cupa_session_cookie_name))


@router.post("/enter", response_model=StatusResponse, dependencies=_write)
async def enter(
    payload: EnterRequest,
    request: Request,
    response: Response,
    cupa: Cupa,
    settings: Settings = Depends(get_settings),
) -> StatusResponse:
    cupa.require_available()
    current = await cupa.status(request.cookies.get(settings.cupa_session_cookie_name))
    if current.session != "none":
        return current  # a repeated tap must not swap the session that may already hold a seat
    token = await cupa.enter(payload.code, client=client_ip(request))
    response.set_cookie(
        key=settings.cupa_session_cookie_name,
        value=token,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        max_age=settings.cupa_session_ttl_days * 24 * 3600,
        path=f"{settings.api_prefix}/cupa-faraonului",
    )
    return StatusResponse(enabled=True, session="entered")


@router.post("/logout", response_model=StatusResponse, dependencies=_write)
async def logout(
    request: Request,
    response: Response,
    cupa: Cupa,
    hub: Events,
    settings: Settings = Depends(get_settings),
) -> StatusResponse:
    """Needs no live session, so that a retry after a lost response succeeds as well."""
    cupa.require_available()
    session = await cupa.session(request.cookies.get(settings.cupa_session_cookie_name))
    if session is not None:
        await cupa.logout(session)
        hub.notify()
    response.delete_cookie(
        key=settings.cupa_session_cookie_name,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        path=f"{settings.api_prefix}/cupa-faraonului",
    )
    return StatusResponse(enabled=True)


@router.get("/snapshot", response_model=Snapshot)
async def snapshot(player: Player, cupa: Cupa) -> Snapshot:
    return await cupa.snapshot(player)


@router.get("/events")
async def events(player: Player, hub: Events) -> StreamingResponse:
    return StreamingResponse(
        hub.stream(),
        media_type="text/event-stream",
        # no-transform keeps Caddy and Cloudflare from compressing, hence buffering, the stream.
        headers={"Cache-Control": f"{_NO_STORE}, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/join", response_model=Snapshot, dependencies=_write)
async def join(
    payload: JoinRequest, request: Request, player: Player, cupa: Cupa, hub: Events
) -> Snapshot:
    await cupa.join(player, payload, client=client_ip(request))
    hub.notify()
    return await cupa.snapshot(player)


@router.post("/leave", response_model=Snapshot, dependencies=_write)
async def leave(payload: LeaveRequest, player: Player, cupa: Cupa, hub: Events) -> Snapshot:
    await cupa.leave(player, payload)
    hub.notify()
    return await cupa.snapshot(player)


@router.post("/release", response_model=Snapshot, dependencies=_write)
async def release(payload: ReleaseRequest, player: Player, cupa: Cupa, hub: Events) -> Snapshot:
    await cupa.release(player, payload)
    hub.notify()
    return await cupa.snapshot(player)


@router.post("/start", response_model=Snapshot, dependencies=_write)
async def start(payload: StartRequest, player: Player, cupa: Cupa, hub: Events) -> Snapshot:
    await cupa.start(player, payload)
    hub.notify()
    return await cupa.snapshot(player)


@router.post("/answer", response_model=Snapshot, dependencies=_write)
async def answer(payload: AnswerRequest, player: Player, cupa: Cupa, hub: Events) -> Snapshot:
    await cupa.answer(player, payload)
    hub.notify()
    return await cupa.snapshot(player)


@router.post("/next", response_model=Snapshot, dependencies=_write)
async def next_question(payload: HostCommand, player: Player, cupa: Cupa, hub: Events) -> Snapshot:
    await cupa.next(player, payload)
    hub.notify()
    return await cupa.snapshot(player)


@router.post("/new-game", response_model=Snapshot, dependencies=_write)
async def new_game(payload: HostCommand, player: Player, cupa: Cupa, hub: Events) -> Snapshot:
    await cupa.new_game(player, payload)
    hub.notify()
    return await cupa.snapshot(player)


@router.post("/reset", response_model=Snapshot, dependencies=_write)
async def reset(payload: ResetRequest, player: Player, cupa: Cupa, hub: Events) -> Snapshot:
    await cupa.reset(player, payload)
    hub.notify()
    return await cupa.snapshot(player)
