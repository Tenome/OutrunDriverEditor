"""The 32-bit xxHash, which OutRun2006Tweaks uses to name textures. Needs nothing but Python."""

MASK = 0xFFFFFFFF
PRIME_1, PRIME_2, PRIME_3, PRIME_4, PRIME_5 = 2654435761, 2246822519, 3266489917, 668265263, 374761393


def rotate_left(value, bits):
    return ((value << bits) | (value >> (32 - bits))) & MASK


def xxh32(data):
    """The 32-bit xxHash with seed 0, which Tweaks uses to name textures."""
    length, position = len(data), 0
    if length >= 16:
        lanes = [(PRIME_1 + PRIME_2) & MASK, PRIME_2, 0, (-PRIME_1) & MASK]
        while position <= length - 16:
            for lane in range(4):
                word = int.from_bytes(data[position:position + 4], "little")
                position += 4
                lanes[lane] = rotate_left((lanes[lane] + word * PRIME_2) & MASK, 13) * PRIME_1 & MASK
        result = (rotate_left(lanes[0], 1) + rotate_left(lanes[1], 7)
                  + rotate_left(lanes[2], 12) + rotate_left(lanes[3], 18)) & MASK
    else:
        result = PRIME_5
    result = (result + length) & MASK
    while position <= length - 4:
        word = int.from_bytes(data[position:position + 4], "little")
        result = rotate_left((result + word * PRIME_3) & MASK, 17) * PRIME_4 & MASK
        position += 4
    while position < length:
        result = rotate_left((result + data[position] * PRIME_5) & MASK, 11) * PRIME_1 & MASK
        position += 1
    result ^= result >> 15
    result = result * PRIME_2 & MASK
    result ^= result >> 13
    result = result * PRIME_3 & MASK
    return result ^ (result >> 16)
