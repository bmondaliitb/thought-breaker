Name:           thought-breaker
Version:        0.1.4
Release:        1%{?dist}
Summary:        Visual thought mapping with connected sticky notes

License:        GPL-3.0-or-later
URL:            https://github.com/bmondaliitb/thought-breaker
Source0:        %{url}/archive/refs/tags/v%{version}/%{name}-%{version}.tar.gz

BuildArch:      noarch
BuildRequires:  appstream
BuildRequires:  desktop-file-utils
BuildRequires:  gtk4
BuildRequires:  libadwaita
BuildRequires:  make
BuildRequires:  python3-cairo
BuildRequires:  python3-devel
BuildRequires:  python3-gobject
Requires:       gtk4
Requires:       libadwaita
Requires:       python3-cairo
Requires:       python3-gobject

%description
Thought Breaker is a GTK4 and Libadwaita application for breaking an idea into
sticky notes, arranging the notes on a zoomable canvas, and connecting related
work with directional dependency arrows.

%prep
%autosetup

%build

%install
%make_install

%check
desktop-file-validate \
  %{buildroot}%{_datadir}/applications/io.github.bmondaliitb.ThoughtBreaker.desktop
appstreamcli validate --no-net \
  %{buildroot}%{_metainfodir}/io.github.bmondaliitb.ThoughtBreaker.metainfo.xml
python3 -m unittest discover -s tests -v

%files
%license %{_datadir}/licenses/thought-breaker/LICENSE
%doc README.md
%{_bindir}/thought-breaker
%{_datadir}/applications/io.github.bmondaliitb.ThoughtBreaker.desktop
%{_datadir}/icons/hicolor/512x512/apps/io.github.bmondaliitb.ThoughtBreaker.png
%{_metainfodir}/io.github.bmondaliitb.ThoughtBreaker.metainfo.xml

%changelog
* Fri Jul 31 2026 Buddhadeb Mondal <buddhadeb.mondal@cern.ch> - 0.1.4-1
- Add Fedora and Ubuntu store integration

* Fri Jul 31 2026 Buddhadeb Mondal <buddhadeb.mondal@cern.ch> - 0.1.3-1
- Initial Fedora package
