#include "stm32g0xx.h"
static void set_resolution(int bits) { if (ADC1->CR & ADC_CR_ADEN) { ADC1->CR |= ADC_CR_ADDIS; } uint32_t c = ADC1->CFGR1 & ~ADC_CFGR1_RES; ADC1->CFGR1 = c | (bits == 8 ? ADC_CFGR1_RES_1 : 0); ADC1->CR |= ADC_CR_ADEN; }
int main(void) { ADC1->CFGR2 = ADC_CFGR2_CKMODE_0; ADC1->CR |= ADC_CR_ADEN; set_resolution(8); set_resolution(12); for (;;); }
