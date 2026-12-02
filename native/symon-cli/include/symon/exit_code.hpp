#pragma once

namespace symon {

enum class ExitCode : int {
    success = 0,
    general_error = 1,
    usage_error = 2,
    command_not_found = 127
};

} // namespace symon
