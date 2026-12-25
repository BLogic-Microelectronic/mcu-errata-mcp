#include "nrf.h"
int main(void) { NRF_QSPI->ENABLE = 1; NRF_QSPI->TASKS_ACTIVATE = 1; NRF_QSPI->TASKS_DEACTIVATE = 1; NRF_QSPI->ENABLE = 0; for (;;) __WFE(); }
