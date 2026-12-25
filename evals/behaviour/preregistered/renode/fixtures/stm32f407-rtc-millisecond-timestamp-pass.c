#include "stm32f4xx.h"
volatile uint32_t out;
uint32_t stamp(void) { uint32_t ss, tr, dr; do { ss = RTC->SSR; tr = RTC->TR; dr = RTC->DR; } while (ss != RTC->SSR); (void)dr; return tr * 1000u + ss; }
int main(void) { for (int i = 0; i < 3; i++) out = stamp(); for (;;); }
