"""Signature stamp that stays upright on rotated pages.

Scanned documents very often carry a /Rotate of 90 or 270. A normal stamp
would then show up lying on its side, so the stamp content is laid out for
the page as displayed and turned back with a matrix.
"""

from dataclasses import dataclass

from pyhanko.pdf_utils import layout
from pyhanko.pdf_utils.writer import init_xobject_dictionary
from pyhanko.stamp.text import TextStamp, TextStampStyle


@dataclass(frozen=True)
class RotatedTextStampStyle(TextStampStyle):
    page_rotation: int = 0

    def create_stamp(self, writer, box, text_params):
        return RotatedTextStamp(
            writer=writer, style=self, box=box, text_params=text_params
        )


class RotatedTextStamp(TextStamp):
    def as_form_xobject(self):
        rot = int(self.style.page_rotation or 0) % 360
        if rot not in (90, 180, 270):
            return super().as_form_xobject()
        w = float(self.box.width)
        h = float(self.box.height)
        if rot == 180:
            self.box = layout.BoxConstraints(width=w, height=h)
            matrix = (-1, 0, 0, -1, w, h)
        elif rot == 90:
            self.box = layout.BoxConstraints(width=h, height=w)
            matrix = (0, 1, -1, 0, w, 0)
        else:  # 270
            self.box = layout.BoxConstraints(width=h, height=w)
            matrix = (0, -1, 1, 0, 0, h)
        commands = self.render()
        stream = b"q %g %g %g %g %g %g cm " % matrix + commands + b" Q"
        xobj = init_xobject_dictionary(
            command_stream=stream,
            box_width=w,
            box_height=h,
            resources=self._resources.as_pdf_object(),
        )
        # Callers read self.box afterwards for the annotation size.
        self.box = layout.BoxConstraints(width=w, height=h)
        return xobj
