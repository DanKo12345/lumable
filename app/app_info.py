from __future__ import annotations

APP_NAME = "LumaBLE"
APP_AUTHOR = "dollza"
APP_AUTHOR_SIGNATURE = "by dollza"
APP_ORGANIZATION = "LumaBLE"
APP_VERSION = "0.5.0"
APP_VERSION_STAGE = "beta"
# LumaBLE currently ships as a beta, so the updater must offer GitHub releases
# marked ``prerelease: true`` — otherwise a beta user would never see the next
# beta. This is a property of the build, not a user-facing channel switch; flip
# it to False for a future stable-only build. ``draft`` is always excluded.
APP_UPDATE_PRERELEASES = True
APP_UPDATE_URL = "https://api.github.com/repos/DanKo12345/lumable/releases"
APP_RELEASES_URL = "https://github.com/DanKo12345/lumable/releases"
APP_CHECKOUT_URL = "https://rgb-controller-dollza.lemonsqueezy.com/checkout/buy/53482924-7a40-488a-adff-e59bb7a58eac"
