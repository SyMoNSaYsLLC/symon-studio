#pragma once

#include <stdexcept>
#include <string>

namespace symon {

class Output;
struct ParsedCommand;

int health_command(const ParsedCommand& command, Output& output);

namespace http {

struct HealthResponse {
    unsigned long status;
    std::string body;
};

class ConnectError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

HealthResponse get_health(unsigned short port, int timeout_ms);

} // namespace http
} // namespace symon
