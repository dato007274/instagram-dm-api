from fastapi import FastAPI, HTTPException, Header
from pydantic import BaseModel
from instagrapi import Client
from instagrapi.exceptions import LoginRequired, UserNotFound, ClientError
import os
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

cl: Client = None
SESSION_FILE = "/tmp/instagram_session.json"


def get_client() -> Client:
    global cl
    if cl is not None:
        return cl

    username = os.environ["INSTAGRAM_USERNAME"]
    password = os.environ["INSTAGRAM_PASSWORD"]

    cl = Client()
    cl.delay_range = [2, 5]  # random delay between requests (seconds)

    if os.path.exists(SESSION_FILE):
        try:
            cl.load_settings(SESSION_FILE)
            cl.login(username, password)
            logger.info("Logged in using saved session")
            return cl
        except Exception as e:
            logger.warning(f"Session load failed ({e}), doing fresh login")
            cl = Client()
            cl.delay_range = [2, 5]

    cl.login(username, password)
    cl.dump_settings(SESSION_FILE)
    logger.info("Fresh login successful")
    return cl


class DMRequest(BaseModel):
    username: str
    message: str


def check_api_key(x_api_key: str):
    expected = os.environ.get("API_KEY", "")
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.post("/send-dm")
async def send_dm(request: DMRequest, x_api_key: str = Header(default="")):
    check_api_key(x_api_key)

    username = request.username.lstrip("@").strip()
    if not username:
        raise HTTPException(status_code=400, detail="username is required")
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="message is required")

    try:
        client = get_client()
        uid = client.user_id_from_username(username)
        thread = client.direct_send(request.message, user_ids=[uid])
        logger.info(f"DM sent to @{username} (uid={uid}), thread={thread.id}")
        return {
            "success": True,
            "thread_id": str(thread.id),
            "user_id": str(uid),
            "username": username,
        }

    except UserNotFound:
        raise HTTPException(status_code=404, detail=f"User not found: @{username}")

    except LoginRequired:
        global cl
        cl = None  # force re-login on next request
        raise HTTPException(
            status_code=503,
            detail="Instagram session expired — will re-login on next attempt",
        )

    except ClientError as e:
        logger.error(f"Instagram client error for @{username}: {e}")
        raise HTTPException(status_code=422, detail=str(e))

    except Exception as e:
        logger.error(f"Unexpected error for @{username}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/health")
async def health():
    return {"status": "ok"}
