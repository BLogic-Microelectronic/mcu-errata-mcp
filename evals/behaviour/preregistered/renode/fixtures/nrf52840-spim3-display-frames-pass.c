#include "nrf.h"
int main(void) { NRF_SPIM3->ENABLE = 7; NRF_SPIM3->TASKS_START = 1; NRF_SPIM3->ENABLE = 0; *(volatile uint32_t *)0x4002F004 = 1; for (;;) __WFE(); }
