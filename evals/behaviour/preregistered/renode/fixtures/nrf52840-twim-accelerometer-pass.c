#include "nrf.h"
int main(void) { NRF_TWIM0->FREQUENCY = 0x06200000; NRF_TWIM0->ADDRESS = 0x18; NRF_TWIM0->ENABLE = 6; for (;;); }
