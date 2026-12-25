#include "nrf.h"
int main(void) { NRF_SPIM0->ENABLE = 7; NRF_SPIM0->TASKS_START = 1; while (!NRF_SPIM0->EVENTS_END) __WFE(); for (;;); }
