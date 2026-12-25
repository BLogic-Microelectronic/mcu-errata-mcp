#include "stm32f4xx.h"
int main(void) { RCC->APB1ENR |= RCC_APB1ENR_PWREN; (void)RCC->APB1ENR; PWR->CR |= PWR_CR_DBP; (void)PWR->CR; RTC->BKP0R = RTC->BKP0R + 1; for (;;); }
