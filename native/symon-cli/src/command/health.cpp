#include <symon/exit_code.hpp>
#include <symon/health.hpp>
#include <symon/output.hpp>
#include <symon/parser.hpp>

#include <charconv>
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <limits>
#include <optional>
#include <string_view>
#include <thread>

namespace symon {
namespace {

struct HealthOptions {
    unsigned short port;
    int timeout_ms;
    int max_retries;
};

std::optional<int> integer(std::string_view text)
{
    if (text.empty()) {
        return std::nullopt;
    }
    int number = 0;
    const auto result = std::from_chars(text.data(), text.data() + text.size(), number);
    if (result.ec != std::errc{} || result.ptr != text.data() + text.size()) {
        return std::nullopt;
    }
    return number;
}

std::optional<int> milliseconds(std::string_view text)
{
    if (text.empty()) {
        return std::nullopt;
    }
    double seconds = 0;
    const auto result = std::from_chars(text.data(), text.data() + text.size(), seconds);
    const double ms = std::ceil(seconds * 1000);
    if (result.ec != std::errc{} || result.ptr != text.data() + text.size()
        || !std::isfinite(ms) || ms < 1 || ms > std::numeric_limits<int>::max()) {
        return std::nullopt;
    }
    return static_cast<int>(ms);
}

std::optional<unsigned short> local_port(std::string_view url)
{
    while (url.ends_with('/')) {
        url.remove_suffix(1);
    }
    constexpr std::string_view origin = "http://127.0.0.1";
    if (url == origin) {
        return static_cast<unsigned short>(80);
    }
    if (!url.starts_with("http://127.0.0.1:")) {
        return std::nullopt;
    }
    const auto port = integer(url.substr(origin.size() + 1));
    if (!port || *port < 1 || *port > 65535) {
        return std::nullopt;
    }
    return static_cast<unsigned short>(*port);
}

std::string_view environment(const char* name)
{
    const char* value = std::getenv(name);
    return value == nullptr ? std::string_view{} : std::string_view{value};
}

HealthOptions remote_config(const ParsedCommand& command)
{
    if (!command.arguments.empty()) {
        throw std::invalid_argument("health takes options in --name=value form");
    }
    auto base = environment("SYMON_REMOTE_API_URL");
    if (base.empty()) {
        base = "http://127.0.0.1:8000";
    }
    int timeout_ms = milliseconds(environment("SYMON_REMOTE_TIMEOUT")).value_or(120000);
    int retries = integer(environment("SYMON_REMOTE_MAX_RETRIES")).value_or(0);
    if (retries < 0 || retries > 10) {
        retries = 0;
    }
    for (const auto& option : command.options) {
        if (option.name == "json" && !option.value) {
            continue;
        }
        if (!option.value) {
            throw std::invalid_argument("--" + option.name + " requires a value in --name=value form");
        }
        if (option.name == "base-url") {
            base = *option.value;
        } else if (option.name == "timeout") {
            const auto timeout = milliseconds(*option.value);
            if (!timeout) {
                throw std::invalid_argument("--timeout must be a positive number of seconds within the WinHTTP range");
            }
            timeout_ms = *timeout;
        } else if (option.name == "max-retries") {
            const auto count = integer(*option.value);
            if (!count || *count < 0 || *count > 10) {
                throw std::invalid_argument("--max-retries must be an integer between 0 and 10");
            }
            retries = *count;
        } else {
            throw std::invalid_argument("Unknown health option: --" + option.name);
        }
    }
    const auto port = local_port(base);
    if (!port) {
        throw std::invalid_argument("--base-url must be http://127.0.0.1[:port] for the Studio health target");
    }
    return {*port, timeout_ms, retries};
}

} // namespace

int health_command(const ParsedCommand& command, Output& output)
{
    try {
        const auto config = remote_config(command);
        for (int attempt = 0;; ++attempt) {
            try {
                const auto response = http::get_health(config.port, config.timeout_ms);
                if (response.status < 200 || response.status >= 300) {
                    output.error("HTTP " + std::to_string(response.status) + ": " + response.body);
                    return static_cast<int>(ExitCode::general_error);
                }
                output.line(response.body);
                return static_cast<int>(ExitCode::success);
            } catch (const http::ConnectError& error) {
                if (attempt >= config.max_retries) {
                    output.error(std::string("remote API unavailable: ") + error.what());
                    return static_cast<int>(ExitCode::general_error);
                }
                std::this_thread::sleep_for(std::chrono::milliseconds(250 * (attempt + 1)));
            }
        }
    } catch (const std::invalid_argument& error) {
        output.error(error.what());
        return static_cast<int>(ExitCode::usage_error);
    } catch (const std::runtime_error& error) {
        output.error(std::string("remote API failed: ") + error.what());
        return static_cast<int>(ExitCode::general_error);
    }
}

} // namespace symon
