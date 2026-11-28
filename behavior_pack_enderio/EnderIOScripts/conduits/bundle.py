BUNDLE_BLOCK_ID = "enderio:conduit_bundle"
BUNDLE_DATA_KEY = "enderio:conduit_bundle"


def new_bundle():
    return {
        "version": 1,
        "parts": {
            "enderio:item": {"sides": {}},
        },
    }
