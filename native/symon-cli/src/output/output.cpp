#include <symon/output.hpp>

namespace symon {

Output::Output(std::ostream& out, std::ostream& err)
    : out_(out), err_(err)
{
}

void Output::line(std::string_view text)
{
    out_ << text << '\n';
}

void Output::error(std::string_view text)
{
    err_ << text << '\n';
}

} // namespace symon
