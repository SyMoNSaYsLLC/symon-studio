#pragma once

#include <optional>
#include <string>

namespace symon {

struct Option {
    std::string name;
    std::optional<std::string> value;
};

} // namespace symon
