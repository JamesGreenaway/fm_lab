/* SPDX-License-Identifier: GPL-3.0-only
 * Yamaha DX7II ACED/AMEM field layout. See Texed dx7-format/src/amem.ts
 * for an independent reference and its hardware-compatibility notes. */
#define DX7II_ACED 49u
#define DX7II_AMEM 35u

static const uint8_t dx7ii_default_amem[DX7II_AMEM] = {
    [4] = 4, [5] = 8, [19] = 50, [23] = 50
};

/* Indexed in Yamaha ACED parameter order. */
static const struct { uint8_t byte, shift, mask; } dx7ii_fields[DX7II_ACED] = {
    {0,0,1},{0,1,1},{0,2,1},{0,3,1},{0,4,1},{0,5,1},
    {1,0,7},{1,3,7},{2,0,7},{2,3,7},{3,0,7},{3,3,7},
    {4,0,3},{4,2,1},{4,3,1},{5,0,3},{5,2,15},{6,0,15},{6,4,3},
    {4,4,7},{7,0,1},{7,1,15},{8,0,127},
    {9,0,127},{10,0,127},{11,0,127},
    {12,0,127},{13,0,127},{14,0,127},{15,0,127},
    {16,0,127},{17,0,127},{18,0,127},{19,0,127},
    {20,0,127},{21,0,127},{22,0,127},{23,0,127},{24,0,7},
    {26,0,127},{27,0,127},{28,0,127},{29,0,127},
    {30,0,127},{31,0,127},{32,0,127},{33,0,127},{34,0,7},{34,3,1}
};

static void dx7ii_pack(const uint8_t *aced, uint8_t *amem)
{
    uint32_t i;
    memset(amem, 0, DX7II_AMEM);
    for (i = 0; i < DX7II_ACED; i++)
        amem[dx7ii_fields[i].byte] |= aced[i] << dx7ii_fields[i].shift;
}

static void dx7ii_unpack(const uint8_t *amem, uint8_t *aced)
{
    uint32_t i;
    for (i = 0; i < DX7II_ACED; i++)
        aced[i] = (amem[dx7ii_fields[i].byte] >> dx7ii_fields[i].shift) & dx7ii_fields[i].mask;
}

static int dx7ii_aced_valid(const uint8_t *aced)
{
    uint32_t i;
    for (i = 0; i < DX7II_ACED; i++)
        if (aced[i] > dx7ii_fields[i].mask)
            return 0;
    return 1;
}
