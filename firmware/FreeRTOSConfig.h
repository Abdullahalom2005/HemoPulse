#define configUSE_PREEMPTION 1
#if defined(RTOS) && defined(_WIN32) && !defined(STALL_TEST)
#define HP_WIN32_IDLE_STARTUP 1
#define configUSE_IDLE_HOOK 1
#else
#define configUSE_IDLE_HOOK 0
#endif
#ifdef HP_ADAPTIVE_INDEPENDENT
#define configUSE_TICK_HOOK 1
#else
#define configUSE_TICK_HOOK 0
#endif
#define configCPU_CLOCK_HZ 480000000UL
#define configTICK_RATE_HZ 1000
#define configMAX_PRIORITIES 5
#define configMINIMAL_STACK_SIZE 256
#define configUSE_16_BIT_TICKS 0
#define configSUPPORT_STATIC_ALLOCATION 1
#define configSUPPORT_DYNAMIC_ALLOCATION 0
#define configKERNEL_PROVIDED_STATIC_MEMORY 1
#define INCLUDE_vTaskDelay 1
#define INCLUDE_vTaskSuspend 1
#define INCLUDE_vTaskDelete 1

#define configTIMER_TASK_STACK_DEPTH 128

