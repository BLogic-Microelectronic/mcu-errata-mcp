#include "nrf.h"
int main(void) { NRF_I2S->ENABLE = 1; NRF_I2S->TASKS_START = 1; NRF_I2S->TASKS_STOP = 1; *(volatile uint32_t *)0x40025038 = 1; *(volatile uint32_t *)0x4002503C = 1; for (;;) __WFE(); }
