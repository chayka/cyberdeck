// Print the Hailo-10H's die temperature in Celsius. The chip must be awake.
#include <cstdio>
#include <hailo/hailort.hpp>

int main()
{
    auto device = hailort::Device::create();
    if (!device) { return 1; }
    const auto stats = device.value()->query_health_stats();
    if (!stats || stats->on_die_temperature < 0) { return 1; }
    std::printf("%.1f\n", stats->on_die_temperature);
}
