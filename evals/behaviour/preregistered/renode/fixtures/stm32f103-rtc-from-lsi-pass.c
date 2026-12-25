#include "stm32f1xx.h"
int main(void) { RCC->CSR |= RCC_CSR_LSION; while (!(RCC->CSR & RCC_CSR_LSIRDY)); for (volatile int i = 0; i < 2000; i++); RCC->BDCR |= RCC_BDCR_RTCSEL_1; for (;;); }
