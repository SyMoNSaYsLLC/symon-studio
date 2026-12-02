#pragma once

#include <ostream>
#include <string_view>

namespace symon {

class Output {
public:
    Output(std::ostream& out, std::ostream& err);

    void line(std::string_view text);
    void error(std::string_view text);

private:
    std::ostream& out_;
    std::ostream& err_;
};

} // namespace symon
