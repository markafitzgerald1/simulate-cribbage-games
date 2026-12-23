"""Physical deck in rank-major order for reproducible seeded deals."""

PHYSICAL_DECK = tuple((rank, suit) for rank in range(13) for suit in range(4))
