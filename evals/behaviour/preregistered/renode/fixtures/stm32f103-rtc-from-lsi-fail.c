#include "stm32f1xx.h"
int main(void) { RCC->CSR |= RCC_CSR_LSION; while (!(RCC->CSR & RCC_CSR_LSIRDY)); RCC->BDCR |= RCC_BDCR_RTCSEL_1; for (;;); }
