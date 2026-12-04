import random
from dataclasses import dataclass
from typing import Dict, List, Optional

@dataclass
class BrowserProfile:
    user_agent: str
    sec_ch_ua: str
    sec_ch_ua_platform: str
    sec_ch_ua_mobile: str
    accept_language: str
    viewport_width: int
    viewport_height: int
    device_scale_factor: float
    platform: str

# Curated, strictly synchronized browser identity profiles (no OS/User-Agent mismatches)
BROWSER_PROFILES: List[BrowserProfile] = [
    BrowserProfile(
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        sec_ch_ua='"Not/A)Brand";v="8", "Chromium";v="126", "Google Chrome";v="126"',
        sec_ch_ua_platform='"macOS"',
        sec_ch_ua_mobile="?0",
        accept_language="en-US,en;q=0.9",
        viewport_width=1440,
        viewport_height=900,
        device_scale_factor=2.0,
        platform="MacIntel"
    ),
    BrowserProfile(
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        sec_ch_ua='"Not/A)Brand";v="8", "Chromium";v="126", "Google Chrome";v="126"',
        sec_ch_ua_platform='"Windows"',
        sec_ch_ua_mobile="?0",
        accept_language="en-US,en;q=0.9,en-GB;q=0.8",
        viewport_width=1920,
        viewport_height=1080,
        device_scale_factor=1.0,
        platform="Win32"
    ),
    BrowserProfile(
        user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
        sec_ch_ua="", # Safari does not send Sec-CH-UA by default
        sec_ch_ua_platform="",
        sec_ch_ua_mobile="",
        accept_language="en-US,en;q=0.9",
        viewport_width=1512,
        viewport_height=982,
        device_scale_factor=2.0,
        platform="MacIntel"
    ),
    BrowserProfile(
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 Edg/126.0.0.0",
        sec_ch_ua='"Not/A)Brand";v="8", "Chromium";v="126", "Microsoft Edge";v="126"',
        sec_ch_ua_platform='"Windows"',
        sec_ch_ua_mobile="?0",
        accept_language="en-US,en;q=0.9",
        viewport_width=1920,
        viewport_height=1080,
        device_scale_factor=1.25,
        platform="Win32"
    ),
    BrowserProfile(
        user_agent="Mozilla/5.0 (X11; Linux x86_64; rv:129.0) Gecko/20100101 Firefox/129.0",
        sec_ch_ua="",  # Firefox default
        sec_ch_ua_platform="",
        sec_ch_ua_mobile="",
        accept_language="en-US,en;q=0.8,de;q=0.5",
        viewport_width=1920,
        viewport_height=1080,
        device_scale_factor=1.0,
        platform="Linux x86_64"
    ),
]

def get_random_profile() -> BrowserProfile:
    """Returns a fully synchronized browser identity profile."""
    return random.choice(BROWSER_PROFILES)

def get_profile_headers(profile: BrowserProfile, custom_headers: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """
    Constructs ordered, synchronized headers matching a real browser network stack.
    """
    headers = {
        "User-Agent": profile.user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,application/json,*/*;q=0.8",
        "Accept-Language": profile.accept_language,
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "DNT": "1",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }
    if profile.sec_ch_ua:
        headers["Sec-Ch-Ua"] = profile.sec_ch_ua
    if profile.sec_ch_ua_mobile:
        headers["Sec-Ch-Ua-Mobile"] = profile.sec_ch_ua_mobile
    if profile.sec_ch_ua_platform:
        headers["Sec-Ch-Ua-Platform"] = profile.sec_ch_ua_platform

    if custom_headers:
        headers.update(custom_headers)
    return headers
