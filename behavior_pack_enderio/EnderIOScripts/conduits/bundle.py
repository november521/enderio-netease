BUNDLE_BLOCK_ID = "enderio:conduit_bundle"
BUNDLE_DATA_KEY = "enderio:conduit_bundle"
ITEM_PART = "enderio:item"


def new_bundle():
    return {
        "version": 1,
        "parts": {
            ITEM_PART: {"sides": {}},
        },
    }
