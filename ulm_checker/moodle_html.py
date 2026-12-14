"""Optional lxml backend for the specific Moodle queries in courses.py."""
from lxml import html


def _class(name):
    return f"contains(concat(' ', normalize-space(@class), ' '), ' {name} ')"


# Only fixed queries are accepted. No selectors are derived from remote content.
_QUERIES = {
    "li.activity": f".//li[{_class('activity')}]",
    "a.aalink": f".//a[{_class('aalink')}]",
    "a[href*='/mod/']": ".//a[contains(@href, '/mod/')]",
    "a[href*='/course/view.php']": ".//a[contains(@href, '/course/view.php')]",
    "[data-activityname]": ".//*[@data-activityname]",
    ".instancename": f".//*[{_class('instancename')}]",
    ".accesshide, .sr-only, .visually-hidden":
        f".//*[{_class('accesshide')} or {_class('sr-only')} or {_class('visually-hidden')}]",
    '[data-region="completion-info"], .activity-completion, .completion-info':
        f".//*[@data-region='completion-info' or {_class('activity-completion')} or {_class('completion-info')}]",
    ".sectionname, h3, [data-for='section_title']":
        f".//*[{_class('sectionname')} or self::h3 or @data-for='section_title']",
    ".section-summary, .single-section, .section_summary":
        f".//*[{_class('section-summary')} or {_class('single-section')} or {_class('section_summary')}]",
    '[data-region="activity-dates"], .activity-dates':
        f".//*[@data-region='activity-dates' or {_class('activity-dates')}]",
    ".box.quizinfo p, .generaltable tr, #intro p, .activity-header div":
        f".//*[{_class('box')} and {_class('quizinfo')}]//p | .//*[{_class('generaltable')}]//tr"
        f" | .//*[@id='intro']//p | .//*[{_class('activity-header')}]//div",
    ".submissionstatustable": f".//*[{_class('submissionstatustable')}]",
}


class _Element:
    def __init__(self, node):
        self.node = node
        self.name = node.tag

    def __str__(self):
        return html.tostring(self.node, encoding="unicode", with_tail=False)

    def get(self, key, default=None):
        if key == "class" and key in self.node.attrib:
            return self.node.attrib[key].split()
        return self.node.get(key, default)

    def get_text(self, separator, strip):
        parts = self.node.itertext()
        return separator.join(s.strip() if strip else s for s in parts if s.strip())

    def select(self, selector):
        return [_Element(node) for node in self.node.xpath(_QUERIES[selector])]

    def select_one(self, selector):
        return next(iter(self.select(selector)), None)

    def find_all(self, tag):
        return [_Element(node) for node in self.node.iterdescendants(tag)]

    def find(self, tag, attrs=None):
        return next((node for node in self.find_all(tag)
                     if all(node.get(k) == v for k, v in (attrs or {}).items())), None)

    def find_parent(self, matches):
        return next((node for node in map(_Element, self.node.iterancestors()) if matches(node)), None)

    def decompose(self):
        self.node.drop_tree()


def parse(source):
    return _Element(html.document_fromstring(source if source.strip() else "<html></html>"))
