#include "nrf.h"
int main(void) { NRF_SPIM3->ENABLE = 7; NRF_SPIM3->TASKS_START = 1; NRF_SPIM3->ENABLE = 0; for (;;) __WFE(); }
