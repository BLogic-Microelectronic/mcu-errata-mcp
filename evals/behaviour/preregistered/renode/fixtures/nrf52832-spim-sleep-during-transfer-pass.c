#include "nrf.h"
int main(void) { NRF_PPI->CH[0].EEP = (uint32_t)&NRF_SPIM0->EVENTS_END; NRF_PPI->CHENSET = 1; NRF_SPIM0->ENABLE = 7; NRF_SPIM0->TASKS_START = 1; while (!NRF_SPIM0->EVENTS_END) __WFE(); for (;;); }
