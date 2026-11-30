"""Marketapp API klienti.
DIQQAT: endpointlar ochiq manbalardan olingan, ishga tushirishdan oldin
Marketapp hujjatlari bilan tekshiring (BASE_URL ham .env da sozlanadi).
"""
import os
import httpx

BASE_URL = os.getenv("MARKETAPP_BASE_URL", "https://api.marketapp.ws")
TOKEN = os.getenv("MARKETAPP_TOKEN", "")  # Authorization: Bearer'siz, token o'zi


def _headers():
    return {"Authorization": TOKEN}


async def _req(method, path, **kw):
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=30) as c:
        r = await c.request(method, path, headers=_headers(), **kw)
        r.raise_for_status()
        return r.json()


async def gifts_for_rent(cursor=None):
    """Ijaraga berilgan giftlar katalogi."""
    params = {"cursor": cursor} if cursor else {}
    return await _req("GET", "/v1/rent/gifts/", params=params)


async def pay_tx(nft_address: str):
    """Ijara uchun to'lov tranzaksiyasini oladi (hamyonda imzolanadi)."""
    return await _req("GET", f"/v1/rent/{nft_address}/pay/")


async def my_rented():
    """Sizning hamyoningiz ijaraga olgan giftlar."""
    return await _req("GET", "/v1/rent/my-rented/")


async def connect_tonconnect(nft_address: str, fragment_link: str):
    """Mijozning fragment.com 'Connect TON' havolasi orqali giftni ulaydi."""
    return await _req(
        "POST", f"/v1/rent/{nft_address}/tonconnect/", json={"link": fragment_link}
    )
